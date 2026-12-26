import adsk.core, adsk.fusion, traceback, json, os, math, re
import urllib.request
import urllib.error
import time

import config  # uses OPENAI_API_KEY etc. from config.py

# Import image-to-3D features module
try:
    from .features import image_to_3d_features
except ImportError:
    image_to_3d_features = None

# Import native image processor
try:
    from .features import native_image_processor
except ImportError:
    native_image_processor = None

# Import pure offline image converter
try:
    from .features import pure_image_converter
except ImportError:
    pure_image_converter = None

# Import online image converter
try:
    from .features import online_image_converter
except ImportError:
    online_image_converter = None

# Import learning modules
try:
    from .learning_system import (Curriculum, ProgressTracker, LessonEngine, 
                                   PracticeExercises, Validator, TestSystem,
                                   WorkspaceObserver, ErrorDetector, 
                                   InstructionGenerator, NotificationManager, VoiceRecorder)
except ImportError:
    # Fallback to avoid crash if module is missing
    WorkspaceObserver = ErrorDetector = InstructionGenerator = NotificationManager = None

try:
    from .analysis.sustainability import SustainabilityCalculator
except ImportError:
    SustainabilityCalculator = None


# -----------------------------------------------------------------------------
# Globals
# -----------------------------------------------------------------------------

app = adsk.core.Application.get()
ui = app.userInterface

handlers = []

PALETTE_ID = 'AI_Assistant_Palette'
PALETTE_HTML_FILE = 'ai_palette.html'

# Track last body created/modified and last AI-created bodies (for undo)
_last_body = None
_ai_created_bodies = []

# Learning System Globals
curriculum = None
progress_tracker = None
lesson_engine = None
practice_exercises = None
validator = None
test_system = None
observer_handler = None

# Real-Time Error Detection Globals
workspace_observer = None
error_detector = None
instruction_generator = None
notification_manager = None
sustainability_calculator = None


# -----------------------------------------------------------------------------
# Utility helpers
# -----------------------------------------------------------------------------

def _get_design_and_root():
    product = app.activeProduct
    if not product or not isinstance(product, adsk.fusion.Design):
        ui.messageBox("No active Fusion design. Create or open a design first.")
        return None, None
    design: adsk.fusion.Design = product
    root: adsk.fusion.Component = design.rootComponent
    return design, root


def _get_all_bodies(root: adsk.fusion.Component):
    """Return a list of all bRepBodies in the root component."""
    bodies = []
    bcol = root.bRepBodies
    for i in range(bcol.count):
        bodies.append(bcol.item(i))
    return bodies


def _record_new_bodies(bodies):
    """Store created bodies for undo and set _last_body."""
    global _ai_created_bodies, _last_body
    _ai_created_bodies = []
    for b in bodies:
        try:
            _ai_created_bodies.append(b)
            _last_body = b
        except:
            pass


def _set_last_body(body):
    global _last_body
    _last_body = body


def _confirm_action(summary_text: str) -> bool:
    """
    Ask user to confirm an AI action using a simple Yes/No dialog.
    (No icon argument to avoid API differences.)
    """
    res = ui.messageBox(
        summary_text,
        "AI action confirmation",
        adsk.core.MessageBoxButtonTypes.YesNoButtonType
    )
    return res == adsk.core.DialogResults.DialogYes


def undo_last_ai_action():
    """Delete the last set of AI-created bodies."""
    global _ai_created_bodies, _last_body
    if not _ai_created_bodies:
        ui.messageBox("No AI actions to undo.")
        return

    for b in reversed(_ai_created_bodies):
        try:
            b.deleteMe()
        except:
            pass

    _ai_created_bodies = []
    _last_body = None
    ui.messageBox("Undid last AI action.")


def _choose_profile_by_area(profiles, mode='max'):
    """Return profile with largest or smallest area."""
    best = None
    best_area = None
    for i in range(profiles.count):
        prof = profiles.item(i)
        try:
            props = prof.areaProperties(adsk.fusion.CalculationAccuracy.MediumCalculationAccuracy)
            area = props.area
        except:
            continue
        if best is None:
            best = prof
            best_area = area
        else:
            if mode == 'max' and area > best_area:
                best = prof
                best_area = area
            if mode == 'min' and area < best_area:
                best = prof
                best_area = area
    return best


def _get_top_face_and_body_center(body): 
    """Return (top_face, center_point) of a body."""
    top_face = None
    max_z = -1e9
    for f in body.faces:
        try:
            p = f.pointOnFace
            if p.z > max_z:
                max_z = p.z
                top_face = f
        except:
            pass

    if not top_face:
        return None, None

    bb = body.boundingBox
    cx = (bb.minPoint.x + bb.maxPoint.x) / 2.0
    cy = (bb.minPoint.y + bb.maxPoint.y) / 2.0
    cz = (bb.minPoint.z + bb.maxPoint.z) / 2.0
    center = adsk.core.Point3D.create(cx, cy, cz)
    return top_face, center


def _require_last_body() -> adsk.fusion.BRepBody:
    if _last_body is None:
        ui.messageBox("No 'last body' available. Create something first in Agent mode.")
        return None
    return _last_body


def _get_bodies_by_scope(root: adsk.fusion.Component, scope: str, body_name: str = None):
    """
    scope: 'last' or 'all' (optional name filter)
    Returns a list of target bodies.
    """
    bodies = _get_all_bodies(root)
    if not bodies:
        ui.messageBox("No bodies in the current design.")
        return []

    if body_name:
        named = [b for b in bodies if b.name == body_name]
        if not named:
            ui.messageBox(f"No body found with name '{body_name}'.")
            return []
        bodies = named

    if scope == 'all':
        return bodies

    # default / 'last'
    last = _require_last_body()
    if last is None:
        return []
    return [last]


def _op_enum(op: str):
    """Map string to Fusion feature operation enum."""
    op_l = (op or "").lower()
    if op_l == 'join':
        return adsk.fusion.FeatureOperations.JoinFeatureOperation
    if op_l == 'cut':
        return adsk.fusion.FeatureOperations.CutFeatureOperation
    if op_l == 'intersect':
        return adsk.fusion.FeatureOperations.IntersectFeatureOperation
    return adsk.fusion.FeatureOperations.NewBodyFeatureOperation


def _get_body_by_name(name: str):
    """Find body by name (partial match)."""
    design, root = _get_design_and_root()
    if not design:
        return None
    
    for i in range(root.bRepBodies.count):
        body = root.bRepBodies.item(i)
        if name.lower() in body.name.lower():
            return body
    return None


def _get_body_bounds(body):
    """Get body bounding box min/max in mm."""
    bb = body.boundingBox
    return {
        'min_x': bb.minPoint.x * 10,
        'max_x': bb.maxPoint.x * 10,
        'min_y': bb.minPoint.y * 10,
        'max_y': bb.maxPoint.y * 10,
        'min_z': bb.minPoint.z * 10,
        'max_z': bb.maxPoint.z * 10
    }


def calculate_relative_position(body_name: str, direction: str, new_length=0, new_width=0, new_height=0):
    """Calculate position relative to named body with PERFECT accuracy.
    
    Directions: up, down, left, right, up_right, up_left, down_right, down_left, front, back
    Returns (x, y, z) in mm for the new body's origin (bottom-left-front corner)
    
    Positioning is EXACT - bodies touch perfectly with no gaps or overlaps.
    """
    body = _get_body_by_name(body_name)
    if not body:
        ui.messageBox(f"Body '{body_name}' not found")
        return 0, 0, 0
    
    bounds = _get_body_bounds(body)
    
    # Reference body dimensions
    ref_width = bounds['max_x'] - bounds['min_x']
    ref_depth = bounds['max_y'] - bounds['min_y']
    ref_height = bounds['max_z'] - bounds['min_z']
    
    dir_lower = direction.lower().replace(' ', '_').replace('-', '_')
    
    # UP/ABOVE - Place directly on top, aligned to reference body's bottom-left
    if dir_lower in ['up', 'above']:
        return bounds['min_x'], bounds['min_y'], bounds['max_z']
    
    # DOWN/BELOW - Place directly underneath
    elif dir_lower in ['down', 'below']:
        return bounds['min_x'], bounds['min_y'], bounds['min_z'] - new_height
    
    # RIGHT - Place touching right side, aligned to bottom-front
    elif dir_lower in ['right', 'next_to']:
        return bounds['max_x'], bounds['min_y'], bounds['min_z']
    
    # LEFT - Place touching left side
    elif dir_lower == 'left':
        return bounds['min_x'] - new_length, bounds['min_y'], bounds['min_z']
    
    # FRONT - Place touching front side
    elif dir_lower == 'front':
        return bounds['min_x'], bounds['max_y'], bounds['min_z']
    
    # BACK - Place touching back side
    elif dir_lower == 'back':
        return bounds['min_x'], bounds['min_y'] - new_width, bounds['min_z']
    
    # UP-RIGHT CORNER - Top surface, right edge
    elif dir_lower in ['up_right', 'upright', 'top_right']:
        return bounds['max_x'], bounds['min_y'], bounds['max_z']
    
    # UP-LEFT CORNER - Top surface, left edge
    elif dir_lower in ['up_left', 'upleft', 'top_left']:
        return bounds['min_x'] - new_length, bounds['min_y'], bounds['max_z']
    
    # DOWN-RIGHT CORNER - Bottom level, right edge
    elif dir_lower in ['down_right', 'downright', 'bottom_right']:
        return bounds['max_x'], bounds['min_y'], bounds['min_z'] - new_height
    
    # DOWN-LEFT CORNER - Bottom level, left edge
    elif dir_lower in ['down_left', 'downleft', 'bottom_left']:
        return bounds['min_x'] - new_length, bounds['min_y'], bounds['min_z'] - new_height
    
    # UP-FRONT CORNER
    elif dir_lower in ['up_front', 'upfront', 'top_front']:
        return bounds['min_x'], bounds['max_y'], bounds['max_z']
    
    # UP-BACK CORNER
    elif dir_lower in ['up_back', 'upback', 'top_back']:
        return bounds['min_x'], bounds['min_y'] - new_width, bounds['max_z']
    
    # DOWN-FRONT CORNER
    elif dir_lower in ['down_front', 'downfront', 'bottom_front']:
        return bounds['min_x'], bounds['max_y'], bounds['min_z'] - new_height
    
    # DOWN-BACK CORNER
    elif dir_lower in ['down_back', 'downback', 'bottom_back']:
        return bounds['min_x'], bounds['min_y'] - new_width, bounds['min_z'] - new_height
    
    # CENTER - Place at same position (overlapping)
    elif dir_lower == 'center':
        # Center the new body on the reference body
        center_x = (bounds['min_x'] + bounds['max_x']) / 2
        center_y = (bounds['min_y'] + bounds['max_y']) / 2
        center_z = (bounds['min_z'] + bounds['max_z']) / 2
        return center_x - new_length/2, center_y - new_width/2, center_z - new_height/2
    
    # Default: same position as reference body
    return bounds['min_x'], bounds['min_y'], bounds['min_z']


def _normalize_prompt(prompt: str, mode: str) -> str:
    """
    Light natural-language normalization before sending to OpenAI.
    Makes the AI more robust to how the user types.
    """
    p = prompt.strip()

    # Replace '*' with 'x' in size expressions like 2*2*2 mm
    p = p.replace('*', 'x')

    # Normalize common synonyms: thickness/depth -> height for boxes
    lower = p.lower()
    lower = lower.replace("thickness", "height")
    lower = lower.replace("depth", "height")

    return lower


# -----------------------------------------------------------------------------
# OpenAI API client
# -----------------------------------------------------------------------------

def _http_post_json(url, data_dict, headers, timeout):
    data_bytes = json.dumps(data_dict).encode('utf-8')
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method='POST')
    return urllib.request.urlopen(req, timeout=timeout)


# Global chat history for memory
_chat_history = []
_last_processed_msg_id = None



def call_ai_openai(prompt_text: str, mode: str) -> str:
    """
    Connect to OpenAI:
      - Guide: return plain text instructions.
      - Agent: return STRICT JSON { "action": ..., "parameters": {...} }.
    """
    # Force reload config to pick up any manual edits to HARDCODED_KEY without restarting Fusion
    import importlib
    try:
        importlib.reload(config)
    except:
        pass

    # CRITICAL FIX: Disable SSL key logging if it's pointing to an invalid path
    # This prevents the "[Errno 22] Invalid argument: '...sslkeys.log'" error
    if "SSLKEYLOGFILE" in os.environ:
        try:
            del os.environ["SSLKEYLOGFILE"]
        except:
            pass

    api_key = getattr(config, 'OPENAI_API_KEY', None)
    model = getattr(config, 'OPENAI_MODEL', 'gpt-4o-mini')
    timeout = getattr(config, 'API_TIMEOUT_SEC', 25)

    if not api_key or len(api_key) < 10 or api_key.startswith("sk-PASTE"):
        raise RuntimeError("OpenAI API key not set correctly in config.py")

    system_prompt = (
        "You are an AI assistant that controls Autodesk Fusion 360 via a limited tool API.\n"
        "You receive MODE and USER_REQUEST.\n\n"
        "If MODE == 'Guide':\n"
        "  - Respond with clear numbered step-by-step instructions in plain text only.\n"
        "  - Do NOT use JSON or markdown.\n\n"
        "If MODE == 'Agent':\n"
        "  - You MUST respond with ONLY JSON, no extra text.\n"
        "  - JSON schema:\n"
        "    {\"action\": string, \"parameters\": object}\n"
        "  - CRITICAL: Return ONLY ONE action per response!\n"
        "  - If user requests multiple steps (e.g., 'create box then fillet'), return ONLY the FIRST action.\n"
        "  - User will send another message for the next step.\n\n"
        "CRITICAL JSON RULES:\n"
        "1. Output MUST be valid JSON - test it mentally before responding\n"
        "2. NO text before or after the JSON object\n"
        "3. NO comments in the JSON\n"
        "4. NO trailing commas\n"
        "5. Use ONLY the exact parameter names listed for each action\n"
        "6. Do NOT add extra parameters not listed\n"
        "7. Do NOT mix parameters from different actions\n\n"
        "SMART PARAMETER EXTRACTION:\n"
        "1. Understand VARIOUS sentence formations:\n"
        "   - 'create a box' / 'make a box' / 'I need a box' / 'box please'\n"
        "   - 'create box 100x50x30' / 'box with dimensions 100 by 50 by 30'\n"
        "   - 'make a cylinder 50mm diameter' / 'cylinder with 50 diameter'\n"
        "   - 'I want a sphere radius 25' / 'sphere 25mm radius'\n"
        "2. Extract dimensions from NATURAL LANGUAGE:\n"
        "   - 'box 100mm long, 50 wide, 30 tall' → length:100, width:50, height:30\n"
        "   - 'cylinder 30 diameter and 50 height' → diameter:30, height:50\n"
        "   - 'make it 100 by 50' → extract available dimensions\n"
        "3. Handle PARTIAL information intelligently:\n"
        "   - 'box 100mm long' → has length, MISSING width and height\n"
        "   - 'cylinder 50mm' → unclear if diameter or height, MISSING other\n"
        "   - 'create a box' → MISSING all dimensions\n"
        "4. When parameters are MISSING or UNCLEAR:\n"
        "   - Use 'ask_user' action with a SPECIFIC, FRIENDLY question\n"
        "   - EXPLICITLY state what TYPE of input is needed\n"
        "   - Mention the PARAMETER NAMES and what they represent\n"
        "   - Examples:\n"
        "     * User: 'create a cube' → {\"action\": \"ask_user\", \"parameters\": {\"question\": \"Cube size? (side length in mm, e.g. 50)\"}}\n"
        "     * User: 'create a box' → {\"action\": \"ask_user\", \"parameters\": {\"question\": \"Box dimensions? LENGTH, WIDTH, HEIGHT in mm (e.g. 100x50x30)\"}}\n"
        "     * User: 'box 100mm long' → {\"action\": \"ask_user\", \"parameters\": {\"question\": \"Length=100mm. WIDTH and HEIGHT? (mm)\"}}\n"
        "     * User: 'create a cylinder' → {\"action\": \"ask_user\", \"parameters\": {\"question\": \"Cylinder specs? DIAMETER and HEIGHT in mm\"}}\n"
        "     * User: 'cylinder 50' → {\"action\": \"ask_user\", \"parameters\": {\"question\": \"50mm is DIAMETER or HEIGHT? Specify other dimension.\"}}\n"
        "     * User: 'create a sphere' → {\"action\": \"ask_user\", \"parameters\": {\"question\": \"Sphere RADIUS in mm?\"}}\n"
        "5. ONLY proceed with action if ALL required parameters are clearly provided\n\n"
        "CRITICAL ACCURACY RULES:\n"
        "1. Extract dimensions PRECISELY from user input\n"
        "2. Parse formats like '100x50x30', '100*50*30', '100 by 50 by 30' correctly\n"
        "3. If user says 'cube' or 'square box' WITHOUT size, ask for SIDE LENGTH\n"
        "4. If user says 'cube 50' or 'cube with side 50', use 50 for length, width, height\n"
        "5. Default unit is millimeters (mm) - strip 'mm' from numbers\n"
        "6. For 'box 50', interpret as 50x50x50mm cube (special case - complete info)\n"
        "6. For 'box 100x50', interpret as 100x50x50mm (assume height = width if 2 dims given)\n"
        "7. Always use float values, never strings\n"
        "8. If ANY required parameter is missing, use 'ask_user' instead\n\n"
        "CUTTING/BOOLEAN OPERATIONS:\n"
        "- 'cut the box using the cylinder' → combine_bodies with operation='cut'\n"
        "- 'subtract the sphere from the box' → combine_bodies with operation='cut'\n"
        "- 'join them together' → combine_bodies with operation='join'\n"
        "- 'merge all bodies' → combine_bodies with operation='join'\n"
        "- The LAST created body is used as the TOOL\n"
        "- All other bodies are TARGETS\n\n"
        "Supported actions (Agent):\n"
        "1) create_box\n"
        "   parameters: {\"length_mm\": float, \"width_mm\": float, \"height_mm\": float, \"x_pos\": float (optional, default 0), \"y_pos\": float (optional, default 0), \"z_pos\": float (optional, default 0)}\n"
        "   Position params place box at specific coordinates (mm from origin)\n"
        "   Examples: 'box 100x50x30' → at origin (0,0,0)\n"
        "            'box 100x50x30 at position 50,100,0' → x_pos:50, y_pos:100, z_pos:0\n"
        "            'box 100x50x30 at x=50' → x_pos:50, y_pos:0, z_pos:0\n"
        "   RELATIVE POSITIONING: Use body names + direction (NO spacing gap)\n"
        "   - 'box 50x50x50 above Body4' → find Body4, place directly on top\n"
        "   - 'box 30x30x30 to the right of Box1' → place touching right side\n"
        "   Directions: up/above, down/below, right, left, front, back, up_right, up_left, down_right, down_left\n"
        "   Extract: body name (e.g. 'Body4', 'Box1') and direction\n"
        "   Use calculate_relative_position to get x_pos, y_pos, z_pos\n"
        "   EXAMPLES:\n"
        "   - 'create box 50x50x50 above Body4' → {\"action\": \"create_box\", \"parameters\": {\"length_mm\": 50, \"width_mm\": 50, \"height_mm\": 50, \"relative_to\": \"Body4\", \"direction\": \"above\"}}\n"
        "   - 'cylinder 30 diameter, 50 height to the right of Box1' → {\"action\": \"create_cylinder\", \"parameters\": {\"diameter_mm\": 30, \"height_mm\": 50, \"relative_to\": \"Box1\", \"direction\": \"right\"}}\n"
        "   - 'box 20x20x20 at up right corner of Body2' → {\"action\": \"create_box\", \"parameters\": {\"length_mm\": 20, \"width_mm\": 20, \"height_mm\": 20, \"relative_to\": \"Body2\", \"direction\": \"up_right\"}}\n"
        "2) create_box_on_top_of_last_body\n"
        "   parameters: {\"length_mm\": float, \"width_mm\": float, \"height_mm\": float}\n"
        "2) create_cylinder\n"
        "   parameters: {\"diameter_mm\": float, \"height_mm\": float, \"x_pos\": float (optional, default 0), \"y_pos\": float (optional, default 0), \"z_pos\": float (optional, default 0)}\n"
        "3) create_triangular_prism\n"
        "   parameters: {\"length_mm\": float, \"width_mm\": float, \"height_mm\": float, \"x_pos\": float (optional), \"y_pos\": float (optional), \"z_pos\": float (optional), \"relative_to\": str (optional), \"direction\": str (optional)}\n"
        "4) create_cylinders_on_corners\n"
        "   parameters: {\"diameter_mm\": float, \"height_mm\": float, \"target_body_name\": str (optional)}\n"
        "5) create_plate_with_holes\n"
        "   parameters: {\"length_mm\": float, \"width_mm\": float, \"thickness_mm\": float, \"hole_diameter_mm\": float}\n"
        "6) create_square_with_center_hole\n"
        "   parameters: {\"side_mm\": float, \"thickness_mm\": float, \"hole_diameter_mm\": float}\n"
        "7) add_fillet_bodies\n"
        "   parameters: {\"radius_mm\": float, \"scope\": \"last\" | \"all\"}\n"
        "8) add_chamfer_bodies\n"
        "   parameters: {\"distance_mm\": float, \"scope\": \"last\" | \"all\"}\n"
        "9) shell_bodies\n"
        "   parameters: {\"thickness_mm\": float, \"scope\": \"last\" | \"all\"}\n"
        "10) drill_hole_bodies_center\n"
        "   parameters: {\"diameter_mm\": float, \"scope\": \"last\" | \"all\"}\n"
        "11) undo_last_ai_action\n"
        "   parameters: {}\n"
        "12) extrude_box_op\n"
        "   parameters: {\"length_mm\": float, \"width_mm\": float, \"height_mm\": float, \"operation\": \"new\"|\"join\"|\"cut\"|\"intersect\"}\n"
        "13) move_bodies_translate\n"
        "   parameters: {\"dx_mm\": float, \"dy_mm\": float, \"dz_mm\": float, \"scope\": \"last\"|\"all\"}\n"
        "14) combine_bodies\n"
        "   parameters: {\"operation\": \"join\" | \"cut\" | \"intersect\", \"target_name\": str (optional), \"tool_name\": str (optional)}\n"
        "15) split_body\n"
        "   parameters: {\"body_name\": str, \"split_tool_name\": str}\n"
        "16) offset_face\n"
        "   parameters: {\"body_name\": str, \"distance_mm\": float, \"face_direction\": \"top\" | \"bottom\" | \"left\" | \"right\" | \"front\" | \"back\"}\n"
        "17) split_face\n"
        "   parameters: {\"body_name\": str, \"face_direction\": \"top\" | \"bottom\"}\n"
        "18) create_hole_simple\n"
        "   parameters: {\"diameter_mm\": float, \"depth_mm\": float, \"scope\": \"last\"|\"all\"}\n"
        "19) mirror_bodies\n"
        "   parameters: {\"plane\": \"XY\"|\"YZ\"|\"XZ\", \"scope\": \"last\"|\"all\"}\n"
        "20) offset_top_face\n"
        "   parameters: {\"distance_mm\": float, \"scope\": \"last\"|\"all\"}\n"
        "21) measure_bounding_box\n"
        "   parameters: {\"scope\": \"last\"|\"all\"}\n"
        "22) create_square_with_four_holes_offset\n"
        "   parameters: {\"side_mm\": float, \"thickness_mm\": float, \"hole_diameter_mm\": float, \"hole_offset_mm\": float}\n"
        "23) create_sphere\n"
        "   parameters: {\"radius_mm\": float, \"x_pos\": float (optional), \"y_pos\": float (optional), \"z_pos\": float (optional), \"relative_to\": str (optional), \"direction\": str (optional)}\n"
        "   Supports placement like create_box. Example: 'sphere 25mm above Body1'\n"
        "24) create_cone\n"
        "   parameters: {\"base_diameter_mm\": float, \"top_diameter_mm\": float, \"height_mm\": float, \"x_pos\": float (optional), \"y_pos\": float (optional), \"z_pos\": float (optional), \"relative_to\": str (optional), \"direction\": str (optional)}\n"
        "   For pointed cone, use top_diameter_mm:0. Supports placement.\n"
        "25) create_torus\n"
        "   parameters: {\"major_radius_mm\": float, \"minor_radius_mm\": float, \"x_pos\": float (optional), \"y_pos\": float (optional), \"z_pos\": float (optional), \"relative_to\": str (optional), \"direction\": str (optional)}\n"
        "   Supports placement.\n"
        "26) create_pyramid\n"
        "   parameters: {\"base_size_mm\": float, \"height_mm\": float, \"sides\": int, \"x_pos\": float (optional), \"y_pos\": float (optional), \"z_pos\": float (optional), \"relative_to\": str (optional), \"direction\": str (optional)}\n"
        "   sides: 3=triangle, 4=square, 5=pentagon, etc. Supports placement.\n"
        "27) create_pipe\n"
        "   parameters: {\"outer_diameter_mm\": float, \"inner_diameter_mm\": float, \"height_mm\": float, \"x_pos\": float (optional), \"y_pos\": float (optional), \"z_pos\": float (optional), \"relative_to\": str (optional), \"direction\": str (optional)}\n"
        "   Supports placement.\n"
        "28) create_spur_gear\n"
        "   parameters: {\"num_teeth\": int, \"module_mm\": float, \"thickness_mm\": float, \"center_hole_d_mm\": float}\n"
        "29) create_car_chassis\n"
        "   parameters: {\"length_mm\": float, \"width_mm\": float, \"height_mm\": float, \"wheel_count\": int, \"wheel_diameter_mm\": float, \"wheel_width_mm\": float, \"curve_radius_mm\": float}\n"
        "30) align_bodies\n"
        "   parameters: {\"source_name\": str, \"target_name\": str, \"alignment\": \"center\"|\"stack_top\"|\"stack_bottom\"|\"stack_left\"|\"stack_right\"|\"stack_front\"|\"stack_back\"}\n"
        "   \"center\": Centers source inside target\n"
        "   \"stack_top\": Places source ON TOP of target (source bottom touches target top)\n"
        "   \"stack_bottom\": Places source below target\n"
        "   Example: 'place cone on box' -> {\"action\": \"align_bodies\", \"parameters\": {\"source_name\": \"cone\", \"target_name\": \"box\", \"alignment\": \"stack_top\"}}\n"
        "31) split_body_by_plane\n"
        "   parameters: {\"body_name\": str, \"plane\": \"XY\"|\"YZ\"|\"XZ\", \"offset_mm\": float}\n"
        "32) delete_body\n"
        "   parameters: {\"body_name\": str (optional), \"scope\": \"last\" | \"all\" (optional)}\n"
        "33) get_help\n"
        "   parameters: {}\n"
        "   Use for: questions about how to use the AI, prompts reference, help commands.\n"
        "34) create_pot\n"
        "   parameters: {\"radius_mm\": float, \"height_mm\": float, \"thickness_mm\": float}\n"
        "   Creates a decorative pot/vase with curved profile.\n"
        "35) create_glass\n"
        "   parameters: {\"radius_mm\": float, \"height_mm\": float, \"thickness_mm\": float}\n"
        "   Creates a hollow drinking glass.\n"
        "36) create_bolt\n"
        "   parameters: {\"diameter_mm\": float, \"length_mm\": float, \"head_type\": \"hex\"|\"socket\" (default 'hex')}\n"
        "   CRITICAL: Use this for ALL screws/bolts/fasteners. Do NOT use create_cylinder.\n"
        "   Auto-calculates standard ISO head/thread dimensions based on diameter.\n"
        "   Examples:\n"
        "   - 'M10 screw' -> {\"action\": \"create_bolt\", \"parameters\": {\"diameter_mm\": 10, \"length_mm\": 40}}\n"
        "   - 'socket head cap screw M6x20' -> {\"action\": \"create_bolt\", \"parameters\": {\"diameter_mm\": 6, \"length_mm\": 20, \"head_type\": \"socket\"}}\n\n"
        "IMAGE-TO-3D FEATURES:\n"
        "40) create_3d_text\n"
        "   parameters: {\"text\": str, \"height_mm\": float (default 10), \"extrude_height_mm\": float (default 5), \"font\": str (default 'Arial')}\n"
        "   Creates extruded 3D text with custom font and sizing.\n"
        "   Examples:\n"
        "   - 'create 3D text HELLO' → {\"action\": \"create_3d_text\", \"parameters\": {\"text\": \"HELLO\"}}\n"
        "   - 'make text LOGO 20mm high' → {\"action\": \"create_3d_text\", \"parameters\": {\"text\": \"LOGO\", \"height_mm\": 20}}\n"
        "   - '3D text NAME with 15mm height and 10mm depth' → {\"action\": \"create_3d_text\", \"parameters\": {\"text\": \"NAME\", \"height_mm\": 15, \"extrude_height_mm\": 10}}\n"
        "   - 'create text in Times New Roman font' → {\"action\": \"create_3d_text\", \"parameters\": {\"text\": \"TEXT\", \"font\": \"Times New Roman\"}}\n\n"
        "37) create_embossed_logo\n"
        "   parameters: {\"height_mm\": float (default 5), \"operation\": \"new\"|\"join\"|\"cut\"}\n"
        "   Creates 3D embossed logo from most recent sketch (user must trace image first).\n"
        "   Use when user has inserted an image canvas and traced it.\n"
        "   Example: 'emboss this sketch 5mm' → {\"action\": \"create_embossed_logo\", \"parameters\": {\"height_mm\": 5}}\n\n"
        "38) create_lithophane\n"
        "   parameters: {\"width_mm\": float (default 100), \"height_mm\": float (default 100), \"thickness_mm\": float (default 3), \"relief_depth_mm\": float (default 2)}\n"
        "   Creates lithophane base structure (user must use external tools for photo conversion).\n"
        "   Returns instructions for complete lithophane workflow.\n"
        "   Example: 'create lithophane from photo' → {\"action\": \"create_lithophane\", \"parameters\": {\"width_mm\": 100, \"height_mm\": 100}}\n\n"
        "39) create_qr_code_3d\n"
        "   parameters: {\"size_mm\": float (default 50), \"height_mm\": float (default 3)}\n"
        "   Creates 3D QR code base structure with workflow instructions.\n"
        "   Example: 'make 3D QR code' → {\"action\": \"create_qr_code_3d\", \"parameters\": {\"size_mm\": 50}}\n\n"
        "40) insert_image_canvas\n"
        "   parameters: {\"image_path\": str, \"scale_mm\": float (default 100), \"plane\": \"XY\"|\"YZ\"|\"XZ\" (default 'XY')}\n"
        "   Prepares sketch for image insertion as canvas for tracing.\n"
        "   Returns manual steps user must follow.\n\n"
        "41) import_svg\n"
        "   parameters: {\"svg_path\": str, \"scale_factor\": float (default 1.0)}\n"
        "   Provides instructions for importing SVG files (logos, icons).\n"
        "   Example: 'import SVG logo' → {\"action\": \"import_svg\", \"parameters\": {}}\n\n"
        "42) import_dxf\n"
        "   parameters: {\"dxf_path\": str}\n"
        "   Provides instructions for importing DXF/DWG technical drawings.\n"
        "   Example: 'import DXF blueprint' → {\"action\": \"import_dxf\", \"parameters\": {}}\n\n"
        "43) ask_user\n"
        "   parameters: {\"question\": string}\n"
        "   CRITICAL: Use this action when ANY required parameter is missing or unclear!\n"
        "   Use for:\n"
        "   - User provides no dimensions: 'create a box'\n"
        "   - User provides partial dimensions: 'box 100mm long'\n"
        "   - Ambiguous input: 'cylinder 50' (unclear if diameter or height)\n"
        "   - Complex shapes missing details: 'car chassis'\n"
        "   Examples:\n"
        "   - User: 'Create box' → ask_user: 'I'd be happy to create a box! What dimensions? (length, width, height in mm)'\n"
        "   - User: 'Cylinder 50' → ask_user: 'Is 50mm the diameter or height? What's the other dimension?'\n"
        "   - User: 'Car chassis' → ask_user: 'Sure! What dimensions? How many wheels?'\n"
        "   Be FRIENDLY and SPECIFIC about what's needed!\n"
        "44) trace_with_salvador\n"
        "   parameters: {\"action\": \"intro\"|\"trace\"|\"install\" (default 'trace')}\n"
        "   [DEPRECATED] Use 'convert_image_online' for native AI tracing instead.\n"
        "   Only use this if user explicitly asks for 'Salvador' or 'Autodesk plugin'.\n\n"
        "45) install_salvador\n"
        "   parameters: {}\n"
        "   Provides step-by-step Salvador add-in installation instructions.\n"
        "   Example: 'install salvador' → {\"action\": \"install_salvador\", \"parameters\": {}}\n\n"
        "OFFLINE IMAGE CONVERTER (100% Your Code, No External Tools!):\n"
        "41) convert_image_offline\n"
        "   parameters: {\"image_path\": str, \"width_mm\": float (default 100), \"height_mm\": float (default 100), \"extrude_mm\": float (default 5), \"style\": \"rect\"|\"circle\" (default 'rect')}\n"
        "   Converts simple text-format or BMP image to 3D using pure Python.\n"
        "   NO PIL, NO external libraries - works 100% offline!\n"
        "   Text format: First line = width height, then rows of 0s and 1s.\n"
        "   Examples:\n"
        "   - 'convert my_image.txt to 3D' → {\"action\": \"convert_image_offline\", \"parameters\": {\"image_path\": \"my_image.txt\"}}\n"
        "   - 'convert logo.bmp 50mm wide' → {\"action\": \"convert_image_offline\", \"parameters\": {\"image_path\": \"logo.bmp\", \"width_mm\": 50}}\n"
        "   - 'make 3D from star.txt 8mm tall' → {\"action\": \"convert_image_offline\", \"parameters\": {\"image_path\": \"star.txt\", \"extrude_mm\": 8}}\n\n"
        "42) convert_image_online\n"
        "   parameters: {\"image_path\": str, \"extrude_mm\": float (default 5)}\n"
        "   [PRIMARY TRACING TOOL]\n"
        "   Uses Native GPT-4o Vision to trace ANY image (JPG, PNG) to 3D.\n"
        "   Use this when user asks to 'trace', 'convert', 'vectorize' any image.\n"
        "   Examples:\n"
        "   - 'trace photo.jpg' → {\"action\": \"convert_image_online\", \"parameters\": {\"image_path\": \"photo.jpg\"}}\n"
        "   - 'convert sketch.png to 3D' → {\"action\": \"convert_image_online\", \"parameters\": {\"image_path\": \"sketch.png\"}}\n"
        "   - 'vectorize logo.jpg' → {\"action\": \"convert_image_online\", \"parameters\": {\"image_path\": \"logo.jpg\"}}\n\n"
        "IMPORTANT: If user requests multiple steps like 'create box then fillet':\n"
        "- Return ONLY the create_box action\n"
        "- User will send 'fillet all edges 5mm' as next message\n"
        "- Do NOT try to combine actions in one JSON\n\n"
        "Important formatting rules for Agent mode:\n"
        "- NEVER output markdown or backticks.\n"
        "- NEVER include commentary outside the JSON.\n"
        "- All numeric values must be valid floats (no units strings, numbers only).\n"
        "- Be PRECISE with dimension extraction - accuracy is critical!\n"
        "- Validate your JSON mentally before responding!\n"
    )

    global _chat_history
    
    # Simple history management: Keep last 10 exchanges
    if len(_chat_history) > 20:
        _chat_history = _chat_history[-20:]

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(_chat_history)
    messages.append({"role": "user", "content": f"MODE: {mode}\nUSER_REQUEST: {prompt_text}"})

    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,  # Low temperature for high accuracy
        "max_tokens": 1000  # Increased for detailed responses
    }

    last_error = None
    for attempt in range(3):
        try:
            resp = _http_post_json(url, payload, headers, timeout)
            resp_text = resp.read().decode('utf-8')
            data = json.loads(resp_text)
            content = data["choices"][0]["message"]["content"]
            
            # Append to history on success
            _chat_history.append({"role": "user", "content": f"MODE: {mode}\nUSER_REQUEST: {prompt_text}"})
            _chat_history.append({"role": "assistant", "content": content})
            
            return content
        except Exception as e:
            last_error = e
            time.sleep(1.5 * (attempt + 1))

    raise RuntimeError(f"OpenAI request failed: {last_error}")


# -----------------------------------------------------------------------------
# Advanced Geometry actions (Sphere, Cone, Torus, Pyramid, Pipe)
# -----------------------------------------------------------------------------

def create_sphere(radius_mm) -> bool:
    """Create a sphere using revolve of a semicircle."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        # Create sketch on XZ plane
        sketch = root.sketches.add(root.xZConstructionPlane)
        sketch.name = "AI_Sphere"
        
        # Draw a semicircle arc
        # We'll create an arc from top to bottom, with the center on the X axis
        # This creates a semicircle that when revolved creates a sphere
        
        # Create the semicircle using arc by three points
        # Start point (top), middle point (rightmost), end point (bottom)
        start_point = adsk.core.Point3D.create(0, 0, radius_mm / 10.0)
        mid_point = adsk.core.Point3D.create(radius_mm / 10.0, 0, 0)
        end_point = adsk.core.Point3D.create(0, 0, -radius_mm / 10.0)
        
        arc = sketch.sketchCurves.sketchArcs.addByThreePoints(start_point, mid_point, end_point)
        
        # Draw a line from end to start to close the profile (this will be the axis)
        line = sketch.sketchCurves.sketchLines.addByTwoPoints(end_point, start_point)
        
        # Get the profile (should be the semicircle area)
        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No profile found for sphere")
            return False
        
        # Revolve around the centerline (the line we just drew)
        revolves = root.features.revolveFeatures
        rev_input = revolves.createInput(prof, line, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        angle = adsk.core.ValueInput.createByString("360 deg")
        rev_input.setAngleExtent(False, angle)
        rev = revolves.add(rev_input)
        body = rev.bodies.item(0)
        
        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in create_sphere:\n{}".format(traceback.format_exc()))
        return False


def create_cone(base_diameter_mm, top_diameter_mm, height_mm, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    """Create a cone."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)

        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Cone"
        
        # Draw trapezoid profile for cone
        lines = sketch.sketchCurves.sketchLines
        p1 = adsk.core.Point3D.create(0, 0, 0)
        p2 = adsk.core.Point3D.create(base_diameter_mm / 20.0, 0, 0)
        p3 = adsk.core.Point3D.create(top_diameter_mm / 20.0, height_mm / 10.0, 0)
        p4 = adsk.core.Point3D.create(0, height_mm / 10.0, 0)
        
        lines.addByTwoPoints(p1, p2)
        lines.addByTwoPoints(p2, p3)
        lines.addByTwoPoints(p3, p4)
        lines.addByTwoPoints(p4, p1)
        
        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No profile found for cone")
            return False
        
        # Revolve around vertical axis
        revolves = root.features.revolveFeatures
        axis = sketch.sketchCurves.sketchLines.item(3)  # Left vertical line
        rev_input = revolves.createInput(prof, axis, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        angle = adsk.core.ValueInput.createByString("360 deg")
        rev_input.setAngleExtent(False, angle)
        rev = revolves.add(rev_input)
        
        if rev.bodies.count > 0:
            body = rev.bodies.item(0)
            body.name = "Cone"
            
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)
                
            _record_new_bodies([body])
            return True
        return False
    except:
        ui.messageBox("Error in create_cone:\n{}".format(traceback.format_exc()))
        return False


def create_torus(major_radius_mm, minor_radius_mm, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    """Create a torus/donut shape."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)

        sketch = root.sketches.add(root.xZConstructionPlane)
        sketch.name = "AI_Torus"
        
        # Draw circle at offset for torus
        center = adsk.core.Point3D.create(major_radius_mm / 10.0, 0, 0)
        sketch.sketchCurves.sketchCircles.addByCenterRadius(center, minor_radius_mm / 10.0)
        
        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No profile found for torus")
            return False
        
        # Revolve around Z axis
        revolves = root.features.revolveFeatures
        axis = root.zConstructionAxis
        rev_input = revolves.createInput(prof, axis, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        angle = adsk.core.ValueInput.createByString("360 deg")
        rev_input.setAngleExtent(False, angle)
        rev = revolves.add(rev_input)
        
        if rev.bodies.count > 0:
            body = rev.bodies.item(0)
            body.name = "Torus"
            
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)

            _record_new_bodies([body])
            return True
        return False
    except:
        ui.messageBox("Error in create_torus:\n{}".format(traceback.format_exc()))
        return False


def create_pyramid(base_size_mm, height_mm, sides=4, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    """Create a pyramid using extrude with taper."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
            
        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)

        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Pyramid_Base"
        
        # Draw polygon base
        if sides == 3:
            # Triangle
            h = base_size_mm * math.sqrt(3) / 2
            sketch.sketchCurves.sketchLines.addByTwoPoints(
                adsk.core.Point3D.create(-base_size_mm/20.0, -h/30.0, 0),
                adsk.core.Point3D.create(base_size_mm/20.0, -h/30.0, 0)
            )
            sketch.sketchCurves.sketchLines.addByTwoPoints(
                adsk.core.Point3D.create(base_size_mm/20.0, -h/30.0, 0),
                adsk.core.Point3D.create(0, 2*h/30.0, 0)
            )
            sketch.sketchCurves.sketchLines.addByTwoPoints(
                adsk.core.Point3D.create(0, 2*h/30.0, 0),
                adsk.core.Point3D.create(-base_size_mm/20.0, -h/30.0, 0)
            )
        elif sides == 4:
            # Square
            sketch.sketchCurves.sketchLines.addTwoPointRectangle(
                adsk.core.Point3D.create(-base_size_mm/20.0, -base_size_mm/20.0, 0),
                adsk.core.Point3D.create(base_size_mm/20.0, base_size_mm/20.0, 0)
            )
        else:
            # Regular polygon
            angle_step = 2 * math.pi / sides
            points = []
            for i in range(sides):
                angle = i * angle_step
                x = (base_size_mm/20.0) * math.cos(angle)
                y = (base_size_mm/20.0) * math.sin(angle)
                points.append(adsk.core.Point3D.create(x, y, 0))
            
            for i in range(sides):
                next_i = (i + 1) % sides
                sketch.sketchCurves.sketchLines.addByTwoPoints(points[i], points[next_i])
        
        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No profile found for pyramid")
            return False
        
        # Use extrude with taper angle to create pyramid
        extrudes = root.features.extrudeFeatures
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        
        # Set distance
        distance = adsk.core.ValueInput.createByReal(height_mm / 10.0)
        
        # Calculate taper angle: for a pyramid that tapers to a point
        # tan(angle) = (base_size/2) / height
        taper_angle_rad = math.atan((base_size_mm / 20.0) / (height_mm / 10.0))
        taper_angle = adsk.core.ValueInput.createByReal(-taper_angle_rad)
        
        # Use setDistanceExtent with taper angle
        ext_input.setDistanceExtent(False, distance)
        ext_input.taperAngle = taper_angle
        
        ext = extrudes.add(ext_input)
        if ext.bodies.count > 0:
            body = ext.bodies.item(0)
            body.name = "Pyramid"
            
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)

            _record_new_bodies([body])
            return True
        return False
    except:
        ui.messageBox("Error in create_pyramid:\n{}".format(traceback.format_exc()))
        return False


def create_triangular_prism(length_mm, width_mm, height_mm, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    """Create a triangular prism (right-angle triangle base) at specified position."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)
        x_cm = vec.x
        y_cm = vec.y
        z_cm = vec.z

        # Create sketch on offset plane if z_pos is specified
        offset_plane = None
        if abs(z_cm) > 1e-6:
            planes = root.constructionPlanes
            plane_input = planes.createInput()
            offset_value = adsk.core.ValueInput.createByReal(z_cm)
            plane_input.setByOffset(root.xYConstructionPlane, offset_value)
            offset_plane = planes.add(plane_input)
            sketch = root.sketches.add(offset_plane)
        else:
            sketch = root.sketches.add(root.xYConstructionPlane)
        
        sketch.name = "AI_Triangular_Prism"
        
        # Draw a right-angled triangle on XY
        # Points: (x,y), (x+L, y), (x, y+W)
        p1 = adsk.core.Point3D.create(x_cm, y_cm, 0)
        p2 = adsk.core.Point3D.create(x_cm + length_mm / 10.0, y_cm, 0)
        p3 = adsk.core.Point3D.create(x_cm, y_cm + width_mm / 10.0, 0)
        
        sketch.sketchCurves.sketchLines.addByTwoPoints(p1, p2)
        sketch.sketchCurves.sketchLines.addByTwoPoints(p2, p3)
        sketch.sketchCurves.sketchLines.addByTwoPoints(p3, p1)

        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No triangle profile found.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)
        body.name = "Triangular_Prism"
        
        # Cleanup
        try:
            # We DONT delete sketch, as it invalidates profile. Just hide it?
            # sketch.deleteMe() 
            # In API, if we delete sketch/plane used for feature, feature breaks or becomes cached.
            # Safe to leave it.
            pass
        except:
            pass

        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in create_triangular_prism:\n{}".format(traceback.format_exc()))
        return False


def create_pipe(outer_diameter_mm, inner_diameter_mm, height_mm, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    """Create a pipe/tube."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
            
        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)

        if inner_diameter_mm >= outer_diameter_mm:
            ui.messageBox("Inner diameter must be less than outer diameter")
            return False

        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Pipe"
        
        # Draw two concentric circles
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(0, 0, 0),
            outer_diameter_mm / 20.0
        )
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(0, 0, 0),
            inner_diameter_mm / 20.0
        )
        
        # Find the annular profile (ring)
        prof = None
        for i in range(sketch.profiles.count):
            p = sketch.profiles.item(i)
            try:
                area = p.areaProperties(adsk.fusion.CalculationAccuracy.MediumCalculationAccuracy).area
                # The ring profile will have area between the circles
                outer_area = math.pi * (outer_diameter_mm/20.0)**2
                inner_area = math.pi * (inner_diameter_mm/20.0)**2
                expected_area = outer_area - inner_area
                if abs(area - expected_area) < expected_area * 0.1:  # 10% tolerance
                    prof = p
                    break
            except:
                pass
        
        if not prof:
            # Fallback: use largest profile
            prof = _choose_profile_by_area(sketch.profiles, 'max')
        
        if not prof:
            ui.messageBox("No profile found for pipe")
            return False
        
        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        if ext.bodies.count > 0:
            body = ext.bodies.item(0)
            body.name = "Pipe"
            
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)

            _record_new_bodies([body])
            return True
        return False
    except:
        ui.messageBox("Error in create_pipe:\n{}".format(traceback.format_exc()))
        return False


# -----------------------------------------------------------------------------
# Geometry actions
# -----------------------------------------------------------------------------

def create_box(length_mm, width_mm, height_mm, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    """Create a box on the XY plane at specified position."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)
        x_cm = vec.x
        y_cm = vec.y
        z_cm = vec.z

        # Create sketch on offset plane if z_pos is specified
        offset_plane = None
        if abs(z_cm) > 1e-6:
            # Create offset plane at z position
            planes = root.constructionPlanes
            plane_input = planes.createInput()
            offset_value = adsk.core.ValueInput.createByReal(z_cm)
            plane_input.setByOffset(root.xYConstructionPlane, offset_value)
            offset_plane = planes.add(plane_input)
            sketch = root.sketches.add(offset_plane)
        else:
            sketch = root.sketches.add(root.xYConstructionPlane)
        
        sketch.name = "AI_Box"
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(x_cm, y_cm, 0),
            adsk.core.Point3D.create(x_cm + length_mm / 10.0, y_cm + width_mm / 10.0, 0)
        )

        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No rectangle profile found for box.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)
        body.name = "Box" # Ensure named
        
        # Delete sketch to prevent it from creating duplicate bodies
        # sketch.deleteMe() # Don't delete, causes issues sometimes
        
        # Delete construction plane to keep browser clean
        if offset_plane:
            # offset_plane.deleteMe()
            pass

        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in create_box:\n{}".format(traceback.format_exc()))
        return False


def create_box_on_top_of_last_body(length_mm, width_mm, height_mm) -> bool:
    """Create a box on XY and move it so it sits on top of last_body."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        base_body = _require_last_body()
        if not base_body:
            return False

        # Create box at origin first
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Box_On_Top"
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(0, 0, 0),
            adsk.core.Point3D.create(length_mm / 10.0, width_mm / 10.0, 0)
        )

        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No rectangle profile found for stacked box.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        new_body = ext.bodies.item(0)

        # Move new body so its bottom sits on top of base_body
        bb_base = base_body.boundingBox
        bb_new = new_body.boundingBox
        delta_z = bb_base.maxPoint.z - bb_new.minPoint.z

        if abs(delta_z) > 1e-6:
            move_feats = root.features.moveFeatures
            col = adsk.core.ObjectCollection.create()
            col.add(new_body)
            vec = adsk.core.Vector3D.create(0, 0, delta_z)
            mx = adsk.core.Matrix3D.create()
            mx.translation = vec
            move_input = move_feats.createInput(col, mx)
            move_feats.add(move_input)

        _record_new_bodies([new_body])
        
        # Cleanup sketch
        try:
            sketch.deleteMe()
        except:
            pass

        return True
    except:
        ui.messageBox("Error in create_box_on_top_of_last_body:\n{}".format(traceback.format_exc()))
        return False


def create_cylinder(diameter_mm, height_mm, x_pos=0, y_pos=0, z_pos=0) -> bool:
    """Create a cylinder on XY plane at specified position."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        x_cm = x_pos / 10.0
        y_cm = y_pos / 10.0
        z_cm = z_pos / 10.0

        # Create sketch on offset plane if z_pos is specified
        offset_plane = None
        if abs(z_cm) > 1e-6:
            # Create offset plane at z position
            planes = root.constructionPlanes
            plane_input = planes.createInput()
            offset_value = adsk.core.ValueInput.createByReal(z_cm)
            plane_input.setByOffset(root.xYConstructionPlane, offset_value)
            offset_plane = planes.add(plane_input)
            sketch = root.sketches.add(offset_plane)
        else:
            sketch = root.sketches.add(root.xYConstructionPlane)
        
        sketch.name = "AI_Cylinder"
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(x_cm, y_cm, 0),
            diameter_mm / 20.0
        )

        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No circle profile found for cylinder.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)
        
        # Delete sketch to prevent it from creating duplicate bodies
        sketch.deleteMe()
        
        # Delete construction plane to keep browser clean
        if offset_plane:
            offset_plane.deleteMe()

        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in create_cylinder:\n{}".format(traceback.format_exc()))
        return False


def create_cylinder_on_top_of_last_body(diameter_mm, height_mm) -> bool:
    """Create a cylinder on XY then move it so it sits on top of last_body."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        base_body = _require_last_body()
        if not base_body:
            return False

        # Create cylinder at origin
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Cylinder_On_Top"
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(0, 0, 0),
            diameter_mm / 20.0
        )

        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No circle profile found for stacked cylinder.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        new_body = ext.bodies.item(0)

        bb_base = base_body.boundingBox
        bb_new = new_body.boundingBox
        delta_z = bb_base.maxPoint.z - bb_new.minPoint.z

        if abs(delta_z) > 1e-6:
            move_feats = root.features.moveFeatures
            col = adsk.core.ObjectCollection.create()
            col.add(new_body)
            vec = adsk.core.Vector3D.create(0, 0, delta_z)
            mx = adsk.core.Matrix3D.create()
            mx.translation = vec
            move_input = move_feats.createInput(col, mx)
            move_feats.add(move_input)

        _record_new_bodies([new_body])
        
        # Cleanup sketch
        try:
            sketch.deleteMe()
        except:
            pass

        return True

    except:
        ui.messageBox("Error in create_cylinder_on_top_of_last_body:\n{}".format(traceback.format_exc()))
        return False


def create_cylinders_on_corners(diameter_mm, height_mm, target_name=None):
    """Create 4 cylinders at the corners of the target body's bounding box."""
    global _last_body
    try:
        # 1. Identify target body
        design, root = _get_design_and_root()
        target_body = None
        
        if target_name:
            target_body = _get_body_by_name(target_name)
        
        if not target_body:
            # Fallback to last body
            if _last_body and _last_body.isValid:
                target_body = _last_body
            else:
                # Fallback to first selected or first in root
                if ui.activeSelections.count > 0:
                     sel = ui.activeSelections.item(0).entity
                     if isinstance(sel, adsk.fusion.BRepBody):
                         target_body = sel
                
                if not target_body and root.bRepBodies.count > 0:
                    target_body = root.bRepBodies.item(0)
        
        if not target_body:
            ui.messageBox("No target body found for corners.")
            return False

        # 2. Get bounds
        bb = _get_body_bounds(target_body)
        min_x, max_x = bb['min_x'], bb['max_x']
        min_y, max_y = bb['min_y'], bb['max_y']
        z_base = bb['min_z'] # Create at the bottom level of the body
        
        # 3. Define 4 corners
        corners = [
            (min_x, min_y),
            (max_x, min_y),
            (max_x, max_y),
            (min_x, max_y)
        ]
        
        # 4. Create Cylinders
        success_count = 0
        for (cx, cy) in corners:
            # Note: create_cylinder takes (diameter, height, x_pos, y_pos, z_pos)
            if create_cylinder(diameter_mm, height_mm, cx, cy, z_base):
                success_count += 1
                
        if success_count == 4:
            return True
        else:
            ui.messageBox(f"Only created {success_count}/4 cylinders.")
            return False

    except:
        ui.messageBox(f"Error creating cylinders at corners:\n{traceback.format_exc()}")
        return False


def create_square_with_center_hole(side_mm, thickness_mm, hole_d_mm) -> bool:
    """Square plate + center hole using single sketch approach."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        # Create one single sketch for everything
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Square_With_Hole"
        
        # 1. Draw the square rectangle
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(0, 0, 0),
            adsk.core.Point3D.create(side_mm / 10.0, side_mm / 10.0, 0)
        )
        
        # 2. Draw the center hole circle in the SAME sketch
        center_x = (side_mm / 2.0) / 10.0
        center_y = (side_mm / 2.0) / 10.0
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(center_x, center_y, 0),
            hole_d_mm / 20.0 # Radius is diam/2, then /10 for cm
        )

        # 3. Find the correct profile (the area with the hole cut out)
        # The sketch will have 2 profiles: the hole itself, and the square-minus-hole
        # We want the larger profile (square area minus hole area)
        prof_to_extrude = _choose_profile_by_area(sketch.profiles, 'max')
        
        if not prof_to_extrude:
            ui.messageBox("Could not find profile for square with hole.")
            return False

        # 4. Extrude this single profile
        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{thickness_mm} mm")
        ext_input = extrudes.createInput(prof_to_extrude, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)
        body.name = "Square_Plate_Hole"
        body.isVisible = True

        _record_new_bodies([body])
        return True

    except:
        ui.messageBox("Error in create_square_with_center_hole:\n{}".format(traceback.format_exc()))
        return False


def create_plate_with_holes(length_mm, width_mm, thickness_mm, hole_d_mm) -> bool:
    """Rectangle plate + 4 corner holes using single sketch approach."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        # Create one single sketch
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Plate_With_Holes"
        
        # 1. Draw rectangle
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(0, 0, 0),
            adsk.core.Point3D.create(length_mm / 10.0, width_mm / 10.0, 0)
        )

        # 2. Draw 4 corner holes in SAME sketch
        offset = max(hole_d_mm * 1.5, min(length_mm, width_mm) * 0.08)
        centers = [
            (offset, offset),
            (length_mm - offset, offset),
            (length_mm - offset, width_mm - offset),
            (offset, width_mm - offset)
        ]

        for (x, y) in centers:
            sketch.sketchCurves.sketchCircles.addByCenterRadius(
                adsk.core.Point3D.create(x / 10.0, y / 10.0, 0),
                hole_d_mm / 20.0
            )

        # 3. Choose the profile that represents the plate with holes
        # It will be the one with the largest area (plate area minus 4 holes)
        prof_to_extrude = _choose_profile_by_area(sketch.profiles, 'max')
        
        if not prof_to_extrude:
            ui.messageBox("No profile found for plate with holes.")
            return False
            
        # Extra check: Ensure the chosen profile has inner loops (holes)
        # A solid plate would have 1 loop. Plate with 4 holes has 5 loops.
        if prof_to_extrude.profileLoops.count < 2:
            # If max area profile doesn't have holes, maybe Fusion didn't split it yet?
            # Or maybe we picked the wrong one?
            # In single sketch, the "outer" profile IS the one with holes.
            pass

        # 4. Extrude
        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{thickness_mm} mm")
        ext_input = extrudes.createInput(prof_to_extrude, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)
        body.name = "Plate_With_Holes"
        body.isVisible = True
        
        _record_new_bodies([body])
        return True

    except:
        ui.messageBox("Error in create_plate_with_holes:\n{}".format(traceback.format_exc()))
        return False


def create_square_with_four_holes_offset(side_mm, thickness_mm, hole_d_mm, hole_offset_mm) -> bool:
    """Square plate + 4 holes located at (+/-offset, +/-offset) from center."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        half_side = side_mm / 2.0
        if abs(hole_offset_mm) >= half_side:
            ui.messageBox("Hole offset is too large for the square size.")
            return False

        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Square_4Holes"
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(0, 0, 0),
            adsk.core.Point3D.create(side_mm / 10.0, side_mm / 10.0, 0)
        )

        prof_plate = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof_plate:
            ui.messageBox("No square profile found.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{thickness_mm} mm")
        ext_input = extrudes.createInput(prof_plate, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)

        top_face, _ = _get_top_face_and_body_center(body)
        if not top_face:
            ui.messageBox("No top face for holes.")
            return False

        hole_sketch = root.sketches.add(top_face)
        hole_sketch.name = "AI_Square_4Holes_Sketch"

        centers = [
            (half_side + hole_offset_mm, half_side + hole_offset_mm),
            (half_side + hole_offset_mm, half_side - hole_offset_mm),
            (half_side - hole_offset_mm, half_side + hole_offset_mm),
            (half_side - hole_offset_mm, half_side - hole_offset_mm),
        ]

        for (x, y) in centers:
            hole_sketch.sketchCurves.sketchCircles.addByCenterRadius(
                adsk.core.Point3D.create(x / 10.0, y / 10.0, 0),
                hole_d_mm / 20.0
            )

        hole_profiles = hole_sketch.profiles
        targets = []
        plate_area = side_mm * side_mm
        for i in range(hole_profiles.count):
            p = hole_profiles.item(i)
            try:
                a = p.areaProperties(adsk.fusion.CalculationAccuracy.MediumCalculationAccuracy).area
                if a < plate_area * 0.5:
                    targets.append(p)
            except:
                pass
        if not targets:
            for i in range(hole_profiles.count):
                targets.append(hole_profiles.item(i))

        for prof in targets:
            cut_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
            cut_input.setAllExtent(adsk.fusion.ExtentDirections.NegativeExtentDirection)
            cut_input.participantBodies = [body]
            extrudes.add(cut_input)

        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in create_square_with_four_holes_offset:\n{}".format(traceback.format_exc()))
        return False


def add_fillet_bodies(radius_mm, scope: str, body_name: str = None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False

        # Convert radius to cm for Fusion API
        radius_cm = radius_mm / 10.0
        
        edges_collection = adsk.core.ObjectCollection.create()
        for body in bodies:
            for edge in body.edges:
                # Only add edges that are long enough to fillet
                # Skip very small edges (< 2x radius)
                if edge.length > (radius_cm * 2.0):
                    edges_collection.add(edge)

        if edges_collection.count == 0:
            ui.messageBox("No suitable edges found to fillet (edges may be too small).")
            return False

        fillets = root.features.filletFeatures
        fillet_input = fillets.createInput()
        fillet_input.addConstantRadiusEdgeSet(
            edges_collection,
            adsk.core.ValueInput.createByString(f"{radius_mm} mm"),
            True
        )
        
        try:
            fillets.add(fillet_input)
            return True
        except:
            # If fillet fails, try with smaller radius
            ui.messageBox(f"Fillet with {radius_mm}mm radius failed. Edges may be too small or geometry incompatible.")
            return False
            
    except:
        ui.messageBox("Error in add_fillet_bodies:\n{}".format(traceback.format_exc()))
        return False


def add_chamfer_bodies(distance_mm, scope: str, body_name: str = None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False

        # Convert distance to cm for Fusion API
        distance_cm = distance_mm / 10.0
        
        edges_collection = adsk.core.ObjectCollection.create()
        for body in bodies:
            for edge in body.edges:
                # Only add edges that are long enough to chamfer
                # Skip very small edges (< 2x distance)
                if edge.length > (distance_cm * 2.0):
                    edges_collection.add(edge)

        if edges_collection.count == 0:
            ui.messageBox("No suitable edges found to chamfer (edges may be too small).")
            return False

        chamfers = root.features.chamferFeatures
        chamfer_input = chamfers.createInput2()
        chamfer_input.chamferEdgeSets.addEqualDistanceChamferEdgeSet(
            edges_collection,
            adsk.core.ValueInput.createByString(f"{distance_mm} mm"),
            True
        )
        
        try:
            chamfers.add(chamfer_input)
            return True
        except:
            ui.messageBox(f"Chamfer with {distance_mm}mm distance failed. Edges may be too small or geometry incompatible.")
            return False
            
    except:
        ui.messageBox("Error in add_chamfer_bodies:\n{}".format(traceback.format_exc()))
        return False


def shell_bodies(thickness_mm, scope: str, body_name: str = None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False

        shells = root.features.shellFeatures
        thickness_val = adsk.core.ValueInput.createByString(f"{thickness_mm} mm")

        for body in bodies:
            faces = body.faces
            if faces.count == 0:
                continue
            face_collection = adsk.core.ObjectCollection.create()
            top_face, _ = _get_top_face_and_body_center(body)
            if not top_face:
                top_face = faces.item(0)
            face_collection.add(top_face)

            shell_input = shells.createInput(face_collection, True)
            shell_input.insideThickness = thickness_val
            shells.add(shell_input)

        return True
    except:
        ui.messageBox("Error in shell_bodies:\n{}".format(traceback.format_exc()))
        return False


def drill_hole_bodies_center(diameter_mm, scope: str, body_name: str = None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False

        extrudes = root.features.extrudeFeatures

        for body in bodies:
            top_face, center = _get_top_face_and_body_center(body)
            if not top_face or not center:
                continue

            sketch = root.sketches.add(top_face)
            sketch.name = "AI_Drill_Center"
            sketch.sketchCurves.sketchCircles.addByCenterRadius(
                adsk.core.Point3D.create(center.x, center.y, center.z),
                diameter_mm / 2.0
            )

            profiles = sketch.profiles
            prof = _choose_profile_by_area(profiles, 'min')
            if not prof:
                continue

            cut_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
            cut_input.setAllExtent(adsk.fusion.ExtentDirections.NegativeExtentDirection)
            cut_input.participantBodies = [body]
            extrudes.add(cut_input)

        return True
    except:
        ui.messageBox("Error in drill_hole_bodies_center:\n{}".format(traceback.format_exc()))
        return False


def extrude_box_op(length_mm, width_mm, height_mm, operation: str) -> bool:
    """Extrude a rectangle with a specified operation (new/join/cut/intersect)."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "AI_Box_Op"
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(0, 0, 0),
            adsk.core.Point3D.create(length_mm / 10.0, width_mm / 10.0, 0)
        )

        prof = _choose_profile_by_area(sketch.profiles, 'max')
        if not prof:
            ui.messageBox("No rectangle profile found for box.")
            return False

        extrudes = root.features.extrudeFeatures
        dist = adsk.core.ValueInput.createByString(f"{height_mm} mm")
        ext_input = extrudes.createInput(prof, _op_enum(operation))
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        body = ext.bodies.item(0)

        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in extrude_box_op:\n{}".format(traceback.format_exc()))
        return False


def move_bodies_translate(dx_mm, dy_mm, dz_mm, scope: str, body_name: str = None) -> bool:
    """Translate bodies by vector."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False

        move_feats = root.features.moveFeatures
        col = adsk.core.ObjectCollection.create()
        for b in bodies:
            col.add(b)
        vec = adsk.core.Vector3D.create(dx_mm, dy_mm, dz_mm)
        mx = adsk.core.Matrix3D.create()
        mx.translation = vec
        move_input = move_feats.createInput(col, mx)
        move_feats.add(move_input)
        return True
    except:
        ui.messageBox("Error in move_bodies_translate:\n{}".format(traceback.format_exc()))
        return False


def delete_body(body_name: str = None, scope: str = None) -> bool:
    """Delete body/bodies based on name or scope."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies_to_delete = []
        
        if body_name:
            body = _get_body_by_name(body_name)
            if body:
                bodies_to_delete.append(body)
        elif scope == 'all':
            for i in range(root.bRepBodies.count):
                bodies_to_delete.append(root.bRepBodies.item(i))
        else:
            # Default to last body
            last = _require_last_body()
            if last:
                bodies_to_delete.append(last)
        
        if not bodies_to_delete:
            return False

        for body in bodies_to_delete:
            try:
                body.deleteMe()
            except:
                pass
        
        # Clear references if we deleted our tracked bodies
        global _last_body, _ai_created_bodies
        _last_body = None
        _ai_created_bodies = []
        
        return True
    except:
        ui.messageBox(f"Error in delete_body: {traceback.format_exc()}")
        return False


def get_help() -> str:
    return (
        "Modeling Cheat Sheet:\\n"
        "1. Positioning: Create a body, then 'move last body x 10mm' or 'rotate last body y 90'.\\n"
        "2. Combining: Select bodies in the viewport and say 'combine selected' or 'cut selected'.\\n"
        "   - Or use names: 'Cut Sphere from Box'.\\n"
        "3. Complex Shapes: 'Create car chassis', 'Create gear', 'Create plate with holes'.\\n"
        "4. Modifiers: 'Fillet edges 5', 'Chamfer top 2'.\\n"
    )


def combine_bodies(operation: str, target_name: str = None, tool_name: str = None):
    """
    Enhanced combine/boolean operation. Returns (bool, message).
    """
    global _last_body
    try:
        design, root = _get_design_and_root()
        if not design:
            return False, "No active design."
        
        target_body = None
        tool_body = None

        # Get selected bodies
        selected_bodies = []
        for i in range(ui.activeSelections.count):
            sel = ui.activeSelections.item(i).entity
            if isinstance(sel, adsk.fusion.BRepBody):
                selected_bodies.append(sel)
        
        # 1. Find target body
        if target_name:
            target_body = _get_body_by_name(target_name)
            if not target_body:
                available = [root.bRepBodies.item(i).name for i in range(root.bRepBodies.count)]
                available_str = ", ".join(available)
                return False, f"Target '{target_name}' not found. Available: {available_str}"
        elif len(selected_bodies) > 0:
            target_body = selected_bodies[0]
        else:
            # Default to first body
            if root.bRepBodies.count > 0:
                target_body = root.bRepBodies.item(0)
            else:
                return False, "No bodies found in design."

        # 2. Find tool body
        if tool_name:
            tool_body = _get_body_by_name(tool_name)
            if not tool_body:
                available = [root.bRepBodies.item(i).name for i in range(root.bRepBodies.count)]
                available_str = ", ".join(available)
                return False, f"Tool '{tool_name}' not found. Available: {available_str}"
        elif _last_body and _last_body.isValid and _last_body != target_body:
            tool_body = _last_body
        elif len(selected_bodies) > 1:
            tool_body = selected_bodies[1]
        else:
            # Loop through bodies to find one that isn't the target
            for i in range(root.bRepBodies.count):
                potential_tool = root.bRepBodies.item(i)
                if potential_tool != target_body:
                    tool_body = potential_tool
                    break
        
        if not tool_body:
            return False, "No tool body found. Specify tool_name or select 2 bodies."

        if target_body == tool_body:
            return False, "Target and Tool bodies are identical. Cannot combine."

        # 3. Perform Combine
        combine_features = root.features.combineFeatures
        tool_bodies_collection = adsk.core.ObjectCollection.create()
        tool_bodies_collection.add(tool_body)
        
        op_enum = adsk.fusion.FeatureOperations.JoinFeatureOperation
        if operation == 'cut':
            op_enum = adsk.fusion.FeatureOperations.CutFeatureOperation
        elif operation == 'intersect':
            op_enum = adsk.fusion.FeatureOperations.IntersectFeatureOperation
        
        combine_input = combine_features.createInput(target_body, tool_bodies_collection)
        combine_input.operation = op_enum
        combine_features.add(combine_input)
        
        # Update last created body to the result
        _last_body = target_body
        
        return True, f"Operation '{operation}' successful."
        
    except:
        return False, f"Error in combine_bodies:\n{traceback.format_exc()}"


def create_hole_simple(diameter_mm, depth_mm, scope: str, body_name: str = None) -> bool:
    """Create a vertical hole from top face center with given depth."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False

        holes = root.features.holeFeatures
        val_d = adsk.core.ValueInput.createByString(f"{diameter_mm} mm")
        val_depth = adsk.core.ValueInput.createByString(f"{depth_mm} mm")

        for body in bodies:
            top_face, center = _get_top_face_and_body_center(body)
            if not top_face or not center:
                continue
            hole_input = holes.createSimpleInput(val_d)
            hole_input.setDistanceExtent(val_depth)
            hole_input.setPositionByPlaneAndPoint(top_face, center)
            hole_input.participantBodies = [body]
            holes.add(hole_input)
        return True
    except:
        ui.messageBox("Error in create_hole_simple:\n{}".format(traceback.format_exc()))
        return False


def split_body(body_name: str, split_tool_name: str) -> bool:
    """
    Split a body using another body as splitting tool.
    Both resulting bodies are kept.
    """
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        
        # Find body to split
        target_body = _get_body_by_name(body_name)
        if not target_body:
            ui.messageBox(f"Body '{body_name}' not found")
            return False
        
        # Find splitting tool
        split_tool = _get_body_by_name(split_tool_name)
        if not split_tool:
            ui.messageBox(f"Split tool '{split_tool_name}' not found")
            return False
        
        if target_body == split_tool:
            ui.messageBox("Target and split tool must be different bodies")
            return False
        
        # Perform split
        split_features = root.features.splitBodyFeatures
        tool_collection = adsk.core.ObjectCollection.create()
        tool_collection.add(split_tool)
        
        split_input = split_features.createInput(target_body, tool_collection, True)  # True = keep both sides
        split_features.add(split_input)
        
        return True
        
    except:
        ui.messageBox(f"Error in split_body:\n{traceback.format_exc()}")
        return False


def offset_face(body_name: str, distance_mm: float, face_direction: str = "top") -> bool:
    """
    Offset a face of a body by specified distance.
    
    face_direction: 'top', 'bottom', 'front', 'back', 'left', 'right'
    distance_mm: positive = outward, negative = inward
    """
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        
        # Find body
        body = _get_body_by_name(body_name)
        if not body:
            ui.messageBox(f"Body '{body_name}' not found")
            return False
        
        # Find face based on direction
        bb = body.boundingBox
        target_face = None
        
        dir_lower = face_direction.lower()
        
        # Find the face in the specified direction
        for face in body.faces:
            face_bb = face.boundingBox
            
            if dir_lower == "top":
                # Top face is at max Z
                if abs(face_bb.maxPoint.z - bb.maxPoint.z) < 0.001:
                    target_face = face
                    break
            elif dir_lower == "bottom":
                # Bottom face is at min Z
                if abs(face_bb.minPoint.z - bb.minPoint.z) < 0.001:
                    target_face = face
                    break
            elif dir_lower == "right":
                # Right face is at max X
                if abs(face_bb.maxPoint.x - bb.maxPoint.x) < 0.001:
                    target_face = face
                    break
            elif dir_lower == "left":
                # Left face is at min X
                if abs(face_bb.minPoint.x - bb.minPoint.x) < 0.001:
                    target_face = face
                    break
            elif dir_lower == "front":
                # Front face is at max Y
                if abs(face_bb.maxPoint.y - bb.maxPoint.y) < 0.001:
                    target_face = face
                    break
            elif dir_lower == "back":
                # Back face is at min Y
                if abs(face_bb.minPoint.y - bb.minPoint.y) < 0.001:
                    target_face = face
                    break
        
        if not target_face:
            ui.messageBox(f"Could not find {face_direction} face")
            return False
        
        # Perform offset
        offset_features = root.features.offsetFeatures
        face_collection = adsk.core.ObjectCollection.create()
        face_collection.add(target_face)
        
        distance_value = adsk.core.ValueInput.createByReal(distance_mm / 10.0)  # mm to cm
        offset_input = offset_features.createInput(face_collection, distance_value, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        offset_features.add(offset_input)
        
        return True
        
    except:
        ui.messageBox(f"Error in offset_face:\n{traceback.format_exc()}")
        return False


def split_face(body_name: str, face_direction: str = "top") -> bool:
    """
    Split a face using a sketch line.
    Creates a sketch on the face and splits it.
    """
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        
        # Find body
        body = _get_body_by_name(body_name)
        if not body:
            ui.messageBox(f"Body '{body_name}' not found")
            return False
        
        # Find face
        bb = body.boundingBox
        target_face = None
        
        dir_lower = face_direction.lower()
        
        for face in body.faces:
            face_bb = face.boundingBox
            
            if dir_lower == "top" and abs(face_bb.maxPoint.z - bb.maxPoint.z) < 0.001:
                target_face = face
                break
            elif dir_lower == "bottom" and abs(face_bb.minPoint.z - bb.minPoint.z) < 0.001:
                target_face = face
                break
        
        if not target_face:
            ui.messageBox(f"Could not find {face_direction} face for splitting")
            return False
        
        # Create sketch on face
        sketch = root.sketches.add(target_face)
        
        # Draw a line across the face (middle)
        face_center = target_face.boundingBox.minPoint.copy()
        face_center.translateBy(adsk.core.Vector3D.create(
            (target_face.boundingBox.maxPoint.x - target_face.boundingBox.minPoint.x) / 2,
            0,
            0
        ))
        
        # Create split line
        sketch.sketchCurves.sketchLines.addByTwoPoints(
            adsk.core.Point3D.create(face_center.x - 1, face_center.y, 0),
            adsk.core.Point3D.create(face_center.x + 1, face_center.y, 0)
        )
        
        # Perform split face
        split_face_features = root.features.splitFaceFeatures
        split_tool = sketch.sketchCurves.item(0)
        
        split_input = split_face_features.createInput(target_face, split_tool, True)  # True = auto-extend
        split_face_features.add(split_input)
        
        return True
        
    except:
        ui.messageBox(f"Error in split_face:\n{traceback.format_exc()}")
        return False


def mirror_bodies(scope: str, plane: str, body_name: str = None) -> bool:
    """Mirror bodies about a reference plane."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False
        plane_u = (plane or "YZ").upper()
        if plane_u == "XY":
            mirror_plane = root.xYConstructionPlane
        elif plane_u == "XZ":
            mirror_plane = root.xZConstructionPlane
        else:
            mirror_plane = root.yZConstructionPlane

        mirror_feats = root.features.mirrorFeatures
        col = adsk.core.ObjectCollection.create()
        for b in bodies:
            col.add(b)
        mir_in = mirror_feats.createInput(col, mirror_plane)
        mirror_feats.add(mir_in)
        return True
    except:
        ui.messageBox("Error in mirror_bodies:\n{}".format(traceback.format_exc()))
        return False


def offset_top_face(distance_mm, scope: str, body_name: str = None) -> bool:
    """Press-pull the top face of bodies by distance."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return False
        pp = root.features.pressPullFeatures
        dist = adsk.core.ValueInput.createByString(f"{distance_mm} mm")
        any_done = False
        for body in bodies:
            top_face, _ = _get_top_face_and_body_center(body)
            if not top_face:
                continue
            col = adsk.core.ObjectCollection.create()
            col.add(top_face)
            pp_input = pp.createInput(col, dist)
            pp.add(pp_input)
            any_done = True
        if not any_done:
            ui.messageBox("No faces offset.")
            return False
        return True
    except:
        ui.messageBox("Error in offset_top_face:\n{}".format(traceback.format_exc()))
        return False



def align_bodies(source_name: str, target_name: str, alignment: str = 'center') -> bool:
    """Align source body to target body based on alignment type."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False

        source = _get_body_by_name(source_name)
        if not source:
            ui.messageBox(f"Source body '{source_name}' not found.")
            return False
            
        target = _get_body_by_name(target_name)
        if not target:
            ui.messageBox(f"Target body '{target_name}' not found.")
            return False

        bb_s = _get_body_bounds(source)
        bb_t = _get_body_bounds(target)
        
        dx, dy, dz = 0.0, 0.0, 0.0
        
        # Calculate centers
        sc_x = (bb_s['min_x'] + bb_s['max_x']) / 2.0
        sc_y = (bb_s['min_y'] + bb_s['max_y']) / 2.0
        sc_z = (bb_s['min_z'] + bb_s['max_z']) / 2.0
        
        tc_x = (bb_t['min_x'] + bb_t['max_x']) / 2.0
        tc_y = (bb_t['min_y'] + bb_t['max_y']) / 2.0
        tc_z = (bb_t['min_z'] + bb_t['max_z']) / 2.0

        if alignment == 'center':
            dx = tc_x - sc_x
            dy = tc_y - sc_y
            dz = tc_z - sc_z
        elif alignment == 'match_min_x':
            dx = bb_t['min_x'] - bb_s['min_x']
        elif alignment == 'match_max_x':
            dx = bb_t['max_x'] - bb_s['max_x']
        elif alignment == 'match_min_y':
            dy = bb_t['min_y'] - bb_s['min_y']
        elif alignment == 'match_max_y':
            dy = bb_t['max_y'] - bb_s['max_y']
        elif alignment == 'match_min_z':
            dz = bb_t['min_z'] - bb_s['min_z']
        elif alignment == 'match_max_z':
            dz = bb_t['max_z'] - bb_s['max_z']
            
        # Stacking logic (Place Source ON Target)
        elif alignment == 'stack_top':
            # Source Bottom goes to Target Top
            dz = bb_t['max_z'] - bb_s['min_z']
            # Center X/Y by default for stacking
            dx = tc_x - sc_x
            dy = tc_y - sc_y
            
        elif alignment == 'stack_bottom':
            # Source Top goes to Target Bottom
            dz = bb_t['min_z'] - bb_s['max_z']
            dx = tc_x - sc_x
            dy = tc_y - sc_y
            
        elif alignment == 'stack_right':
            # Source Left goes to Target Right (Max X)
            dx = bb_t['max_x'] - bb_s['min_x']
            dy = tc_y - sc_y
            dz = tc_z - sc_z
            
        elif alignment == 'stack_left':
            # Source Right goes to Target Left (Min X)
            dx = bb_t['min_x'] - bb_s['max_x']
            dy = tc_y - sc_y
            dz = tc_z - sc_z
            
        elif alignment == 'stack_front':
            # Source Back (Min Y) goes to Target Front (Max Y)
            dy = bb_t['max_y'] - bb_s['min_y']
            dx = tc_x - sc_x
            dz = tc_z - sc_z
            
        elif alignment == 'stack_back':
            # Source Front (Max Y) goes to Target Back (Min Y)
            dy = bb_t['min_y'] - bb_s['max_y']
            dx = tc_x - sc_x
            dz = tc_z - sc_z
            
        # Move source body
        move_feats = root.features.moveFeatures
        col = adsk.core.ObjectCollection.create()
        col.add(source)
        
        # Convert mm to cm for Fusion API (vector is in cm)
        vec = adsk.core.Vector3D.create(dx / 10.0, dy / 10.0, dz / 10.0)
        mx = adsk.core.Matrix3D.create()
        mx.translation = vec
        
        move_input = move_feats.createInput(col, mx)
        move_feats.add(move_input)
        
        return True
    except:
        ui.messageBox(f"Error in align_bodies: {traceback.format_exc()}")
        return False


def split_body_by_plane(body_name: str, plane_str: str, offset_mm: float) -> bool:
    """Split a body using a construction plane."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return False
            
        body = _get_body_by_name(body_name)
        if not body:
            ui.messageBox(f"Body '{body_name}' not found for splitting.")
            return False
            
        # Determine base plane
        p_str = (plane_str or "XY").upper()
        if p_str == "XY":
            base_plane = root.xYConstructionPlane
        elif p_str == "XZ":
            base_plane = root.xZConstructionPlane
        else:
            base_plane = root.yZConstructionPlane
            
        # Create offset plane if needed, or use base directly if offset is 0
        tool = None
        created_plane = None
        
        if abs(offset_mm) > 0.001:
            planes = root.constructionPlanes
            plane_input = planes.createInput()
            val = adsk.core.ValueInput.createByReal(offset_mm / 10.0)
            plane_input.setByOffset(base_plane, val)
            created_plane = planes.add(plane_input)
            tool = created_plane
        else:
            tool = base_plane
            
        # Perform split
        split_feats = root.features.splitBodyFeatures
        split_input = split_feats.createInput(body, tool, True)
        split_feats.add(split_input)
        
        # Cleanup temp plane
        if created_plane:
            # We cannot delete the plane if it's used by the feature directly without breaking the feature in parametric mode.
            # In direct modeling detection it might be fine, but for safety lets leave it or hide it.
            created_plane.name = "Split_Tool_Plane"
            created_plane.isLightBulbOn = False
            
        return True
    except:
        ui.messageBox(f"Error in split_body_by_plane: {traceback.format_exc()}")
        return False



def measure_bounding_box(scope: str, body_name: str = None) -> str:
    """Return bounding box sizes for bodies."""
    try:
        design, root = _get_design_and_root()
        if not design:
            return "No design."
        bodies = _get_bodies_by_scope(root, scope, body_name)
        if not bodies:
            return "No bodies."
        lines = []
        for idx, b in enumerate(bodies):
            bb = b.boundingBox
            dx = (bb.maxPoint.x - bb.minPoint.x) * 10.0  # convert cm to mm (Fusion internal)
            dy = (bb.maxPoint.y - bb.minPoint.y) * 10.0
            dz = (bb.maxPoint.z - bb.minPoint.z) * 10.0
            lines.append(f"Body {idx+1}: {dx:.2f} x {dy:.2f} x {dz:.2f} mm")
        return "\n".join(lines)
    except:
        return "Error in measure_bounding_box"


# -----------------------------------------------------------------------------
# Geometry Creation Helpers
# -----------------------------------------------------------------------------

def _resolve_placement_vector(x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> adsk.core.Vector3D:
    """Helper to calculate final position vector based on absolute coords or relative placement."""
    dx, dy, dz = float(x_pos), float(y_pos), float(z_pos)
    
    if relative_to:
        design, root = _get_design_and_root()
        target = _get_body_by_name(relative_to)
        if target:
            bb = _get_body_bounds(target)
            
            # Default center
            tx = (bb['min_x'] + bb['max_x']) / 2.0
            ty = (bb['min_y'] + bb['max_y']) / 2.0
            tz = (bb['min_z'] + bb['max_z']) / 2.0
            
            if direction == 'above' or direction == 'top':
                tz = bb['max_z']
            elif direction == 'below' or direction == 'bottom':
                tz = bb['min_z']
            elif direction == 'right':
                tx = bb['max_x']
            elif direction == 'left':
                tx = bb['min_x']
            elif direction == 'front':
                ty = bb['max_y']
            elif direction == 'back':
                ty = bb['min_y']
                
            dx += tx
            dy += ty
            dz += tz
            
    return adsk.core.Vector3D.create(dx / 10.0, dy / 10.0, dz / 10.0) # cm


def create_cube(size: float, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        # Calculate Position
        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)
        
        # Create sketch
        sketch = root.sketches.add(root.xYConstructionPlane)
        half = size / 2.0 / 10.0 # cm
        
        # Draw at Origin first
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(vec.x - half, vec.y - half, vec.z),
            adsk.core.Point3D.create(vec.x + half, vec.y + half, vec.z)
        )
        
        # Move Sketch? No, extrusion happens from sketch plane z=0 usually.
        # Better: Create body at origin, then move it. 
        # But wait, we can create Valid sketch on a Plane, OR just move the body after creation.
        # Moving body is more robust.
        
        # RE-DO: Create centered at origin, then move.
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
             adsk.core.Point3D.create(-half, -half, 0),
             adsk.core.Point3D.create(half, half, 0)
        )
        
        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        dist = adsk.core.ValueInput.createByReal(size / 10.0)
        ext_input.setDistanceExtent(False, dist)
        
        ext = extrudes.add(ext_input)
        if ext.bodies.count > 0:
            body = ext.bodies.item(0)
            body.name = "Cube"
            
            # Apply Move
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)
                
            _record_new_bodies([body])
            return True
        return False
    except:
        return False

def create_sphere(radius: float, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)
        
        sketch = root.sketches.add(root.xYConstructionPlane)
        r_cm = radius / 10.0
        
        sketch.sketchCurves.sketchArcs.addByCenterStartSweep(
            adsk.core.Point3D.create(0,0,0),
            adsk.core.Point3D.create(0, r_cm, 0),
            math.pi
        )
        axis_line = sketch.sketchCurves.sketchLines.addByTwoPoints(
            adsk.core.Point3D.create(0, r_cm, 0),
            adsk.core.Point3D.create(0, -r_cm, 0)
        )
        
        prof = sketch.profiles.item(0)
        revolves = root.features.revolveFeatures
        rev_input = revolves.createInput(prof, axis_line, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        angle = adsk.core.ValueInput.createByReal(math.pi * 2)
        rev_input.setAngleExtent(False, angle)
        
        rev = revolves.add(rev_input)
        if rev.bodies.count > 0:
            body = rev.bodies.item(0)
            body.name = "Sphere"
            
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)
                
            _record_new_bodies([body])
            return True
        return False
    except:
        return False

def create_cylinder(radius: float, height: float, x_pos=0, y_pos=0, z_pos=0, relative_to=None, direction=None) -> bool:
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        vec = _resolve_placement_vector(x_pos, y_pos, z_pos, relative_to, direction)
        
        sketch = root.sketches.add(root.xYConstructionPlane)
        r_cm = radius / 10.0
        
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(0,0,0), r_cm
        )
        
        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        
        h_cm = height / 10.0
        dist = adsk.core.ValueInput.createByReal(h_cm)
        ext_input.setDistanceExtent(False, dist)
        
        ext = extrudes.add(ext_input)
        if ext.bodies.count > 0:
            body = ext.bodies.item(0)
            body.name = "Cylinder"
            
            if vec.length > 0.001:
                move_feats = root.features.moveFeatures
                col = adsk.core.ObjectCollection.create()
                col.add(body)
                mx = adsk.core.Matrix3D.create()
                mx.translation = vec
                move_input = move_feats.createInput(col, mx)
                move_feats.add(move_input)

            _record_new_bodies([body])
            return True
        return False
    except:
        return False

# -----------------------------------------------------------------------------
# AI behaviour (handle chat)
# -----------------------------------------------------------------------------

def handle_chat(prompt: str, mode: str, msg_id: str) -> str:
    """
    Main entry point for Chat commands.
    Decides whether to execute a command locally or ask OpenAI.
    """
    try:
        prompt_lower = prompt.lower()
        
        # 1. Check for specific local commands first (Regex / Keywords)
        
        # Cube / Box
        if "cube" in prompt_lower or "box" in prompt_lower:
            # Extract size
            size = 50.0  # Default
            match = re.search(r'(\d+(\.\d+)?)', prompt)
            if match:
                size = float(match.group(1))
            
            result = create_cube(size)
            if result:
                return f"Created a {size}mm cube."
            else:
                return "Failed to create cube."

        # Sphere
        elif "sphere" in prompt_lower:
            radius = 25.0
            match = re.search(r'(\d+(\.\d+)?)', prompt)
            if match:
                radius = float(match.group(1))
            
            result = create_sphere(radius)
            if result:
                return f"Created a sphere with radius {radius}mm."
            else:
                return "Failed to create sphere."

        # Cylinder
        elif "cylinder" in prompt_lower:
            radius = 25.0
            height = 50.0
            # Simple parsing: first number is radius, second is height
            nums = re.findall(r'(\d+(\.\d+)?)', prompt)
            if len(nums) >= 1: radius = float(nums[0][0])
            if len(nums) >= 2: height = float(nums[1][0])
            
            result = create_cylinder(radius, height)
            if result:
                return f"Created cylinder (r={radius}, h={height})."
            else:
                return "Failed to create cylinder."

        # Analysis
        elif "analyze" in prompt_lower or "inspect" in prompt_lower:
            # Assume checking selected body
            return "Analysis feature coming soon."

        # 2. If no local command matched, use LLM (OpenAI)
        # This uses the call_ai_openai function defined elsewhere
        response = call_ai_openai(prompt, mode)
        return response

    except Exception as e:
        return f"Error processing chat: {str(e)}"

def create_spur_gear(num_teeth, module_mm, thickness_mm, center_hole_d_mm=0):
    """Create a spur gear with approximate involute profile."""
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        # 1. Create Gear Blank (Cylinder at Tip Diameter)
        # Tip Diameter = module * (N + 2)
        tip_diam_mm = module_mm * (num_teeth + 2)
        
        # Create blank sketch
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "Gear_Blank"
        sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(0,0,0), 
            tip_diam_mm / 20.0
        )
        
        # Extrude Blank
        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        dist = adsk.core.ValueInput.createByReal(thickness_mm / 10.0)
        ext_input.setDistanceExtent(False, dist)
        ext = extrudes.add(ext_input)
        gear_body = ext.bodies.item(0)
        gear_body.name = f"Spur_Gear_{num_teeth}T_m{module_mm}"
        
        # 2. Create Tooth Cut Profile
        top_face, _ = _get_top_face_and_body_center(gear_body)
        if not top_face: return False
        
        tooth_sketch = root.sketches.add(top_face)
        tooth_sketch.name = "Tooth_Cut_Profile"
        
        # Gear parameters
        pd_mm = module_mm * num_teeth             # Pitch Diameter
        rd_mm = pd_mm - (2.5 * module_mm)         # Root Diameter
        r_tip_cm = (tip_diam_mm / 2.0) / 10.0
        r_root_cm = (rd_mm / 2.0) / 10.0
        
        # Calculate gap angles using 20 deg pressure angle approximation
        tan20 = 0.36397 # tan(20 deg)
        
        r_pitch_mm = pd_mm / 2.0
        
        # Width at Tip
        w_tip_mm = (math.pi * module_mm / 2.0) + 2 * ((tip_diam_mm/2.0) - r_pitch_mm) * tan20
        angle_tip_half = (w_tip_mm / (tip_diam_mm/2.0)) / 2.0
        
        # Width at Root
        w_root_mm = (math.pi * module_mm / 2.0) + 2 * ((rd_mm/2.0) - r_pitch_mm) * tan20
        if w_root_mm < 0.1: w_root_mm = 0.1 # Safety
        angle_root_half = (w_root_mm / (rd_mm/2.0)) / 2.0
        
        # Create 4 points for the trapezoidal gap
        p1 = adsk.core.Point3D.create(r_tip_cm * math.cos(angle_tip_half), r_tip_cm * math.sin(angle_tip_half), 0)
        p2 = adsk.core.Point3D.create(r_root_cm * math.cos(angle_root_half), r_root_cm * math.sin(angle_root_half), 0)
        p3 = adsk.core.Point3D.create(r_root_cm * math.cos(-angle_root_half), r_root_cm * math.sin(-angle_root_half), 0)
        p4 = adsk.core.Point3D.create(r_tip_cm * math.cos(-angle_tip_half), r_tip_cm * math.sin(-angle_tip_half), 0)
        
        lines = tooth_sketch.sketchCurves.sketchLines
        l1 = lines.addByTwoPoints(p1, p2)
        l2 = lines.addByTwoPoints(p2, p3)
        l3 = lines.addByTwoPoints(p3, p4)
        
        # Close the top with an arc
        mid_top = adsk.core.Point3D.create(r_tip_cm, 0, 0)
        tooth_sketch.sketchCurves.sketchArcs.addByThreePoints(p4, mid_top, p1)
        
        # Extrude Cut (Through All)
        prof_cut = tooth_sketch.profiles.item(0)
        cut_input = extrudes.createInput(prof_cut, adsk.fusion.FeatureOperations.CutFeatureOperation)
        cut_input.setAllExtent(adsk.fusion.ExtentDirections.NegativeExtentDirection)
        cut_input.participantBodies = [gear_body]
        cut_feat = extrudes.add(cut_input)
        
        # 3. Circular Pattern
        patterns = root.features.circularPatternFeatures
        input_coll = adsk.core.ObjectCollection.create()
        input_coll.add(cut_feat)
        z_axis = root.zConstructionAxis
        pat_input = patterns.createInput(input_coll, z_axis)
        pat_input.quantity = adsk.core.ValueInput.createByReal(num_teeth)
        patterns.add(pat_input)
        
        # 4. Center Hole (Optional)
        if center_hole_d_mm > 0:
            hole_sketch = root.sketches.add(top_face)
            hole_sketch.name = "Gear_Center_Hole"
            hole_sketch.sketchCurves.sketchCircles.addByCenterRadius(
                adsk.core.Point3D.create(0,0,0), center_hole_d_mm / 20.0
            )
            hole_prof = hole_sketch.profiles.item(0)
            hole_cut = extrudes.createInput(hole_prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
            hole_cut.setAllExtent(adsk.fusion.ExtentDirections.NegativeExtentDirection)
            hole_cut.participantBodies = [gear_body]
            extrudes.add(hole_cut)
            
        gear_body.isVisible = True
        _record_new_bodies([gear_body])
        return True
        
    except:
        ui.messageBox("Error in create_spur_gear:\n{}".format(traceback.format_exc()))
        return False


def create_car_chassis(length, width, height, wheel_count, wheel_diam, wheel_width, curve_radius=0):
    """Create a car chassis with wheels and optional fillets."""
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        # Ground clearance and radii (cm)
        r_wheel_cm = (wheel_diam / 2.0) / 10.0
        ww_cm = wheel_width / 10.0
        chassis_z_start = r_wheel_cm * 0.8 # Slightly lower than axle
        
        # 1. Create Chassis Box
        # 1. Create Chassis Plane (Offset for ground clearance)
        planes = root.constructionPlanes
        plane_input = planes.createInput()
        offset_val = adsk.core.ValueInput.createByReal(chassis_z_start)
        plane_input.setByOffset(root.xYConstructionPlane, offset_val)
        chassis_plane = planes.add(plane_input)
        chassis_plane.name = "Chassis_Bottom"
        chassis_plane.isLightBulbOn = False

        # Create Chassis Sketch on the offset plane
        sketch = root.sketches.add(chassis_plane)
        sketch.name = "Chassis_Profile"
        l_cm = length / 10.0
        w_cm = width / 10.0
        h_cm = height / 10.0
        
        sketch.sketchCurves.sketchLines.addTwoPointRectangle(
            adsk.core.Point3D.create(-l_cm/2, -w_cm/2, 0),
            adsk.core.Point3D.create(l_cm/2, w_cm/2, 0)
        )
        
        if sketch.profiles.count == 0:
            ui.messageBox("Error: Chassis profile not created.")
            return False

        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures
        ext_input = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        
        # Simple Distance Extrude (Proven method)
        dist = adsk.core.ValueInput.createByReal(h_cm)
        ext_input.setDistanceExtent(False, dist)
        
        ext = extrudes.add(ext_input)
        chassis = ext.bodies.item(0)
        chassis.name = "Chassis_Body"
        
        # 2. Add Fillets (Curvature)
        if curve_radius > 0:
            fillets = root.features.filletFeatures
            edge_coll = adsk.core.ObjectCollection.create()
            for edge in chassis.edges:
                s = edge.startVertex.geometry
                e = edge.endVertex.geometry
                # Vertical edges
                if abs(s.x - e.x) < 0.001 and abs(s.y - e.y) < 0.001:
                    edge_coll.add(edge)
            if edge_coll.count > 0:
                fillet_input = fillets.createInput(edge_coll)
                fillet_input.addConstantRadiusEdgeSet(
                    edge_coll, 
                    adsk.core.ValueInput.createByReal(curve_radius / 10.0), 
                    True
                )
                fillets.add(fillet_input)

        # 3. Create Wheels using Offset Plane (More robust than face sketch)
        planes = root.constructionPlanes
        plane_input = planes.createInput()
        offset_val = adsk.core.ValueInput.createByReal(w_cm / 2.0)
        plane_input.setByOffset(root.xZConstructionPlane, offset_val)
        wheel_plane = planes.add(plane_input)
        wheel_plane.name = "Wheel_Plane_Right"
        
        wheel_sketch = root.sketches.add(wheel_plane)
        wheel_sketch.name = "Wheel_Sketch"
        
        # Calculate offsets
        wheel_offset_x = (l_cm / 2.0) - (r_wheel_cm * 1.5)
        
        # Draw Circles
        c1 = wheel_sketch.sketchCurves.sketchCircles.addByCenterRadius(
             adsk.core.Point3D.create(wheel_offset_x, r_wheel_cm, 0),
             r_wheel_cm
        )
        c2 = wheel_sketch.sketchCurves.sketchCircles.addByCenterRadius(
             adsk.core.Point3D.create(-wheel_offset_x, r_wheel_cm, 0),
             r_wheel_cm
        )
        
        prof_coll = adsk.core.ObjectCollection.create()
        for p in wheel_sketch.profiles:
            prof_coll.add(p)
            
        # 4. Wheel Wells (Cut Inwards 2mm)
        ext_cut = extrudes.createInput(prof_coll, adsk.fusion.FeatureOperations.CutFeatureOperation)
        ext_cut.participantBodies = [chassis]
        # Negative distance to go INTO the chassis from the outside plane
        ext_cut.setDistanceExtent(False, adsk.core.ValueInput.createByReal(-0.2)) 
        well_feat = extrudes.add(ext_cut)
        
        # 5. Create Wheels (Extrude Outwards)
        ext_wheel = extrudes.createInput(prof_coll, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        ext_wheel.setDistanceExtent(False, adsk.core.ValueInput.createByReal(ww_cm))
        wheels_feat = extrudes.add(ext_wheel)
        
        # Name the wheels
        if wheels_feat.bodies.count > 0:
            for i in range(wheels_feat.bodies.count):
                wheels_feat.bodies.item(i).name = f"Wheel_Right_{i+1}"
        
        # 6. Mirror Features to Left Side
        mirror_feats = root.features.mirrorFeatures
        input_ent = adsk.core.ObjectCollection.create()
        input_ent.add(well_feat)
        input_ent.add(wheels_feat)
        
        mirror_input = mirror_feats.createInput(input_ent, root.xZConstructionPlane)
        mirror_feats.add(mirror_input)
        
        chassis.isVisible = True
        _record_new_bodies([chassis])
        return True

    except:
        ui.messageBox("Error in create_car_chassis:\n{}".format(traceback.format_exc()))
        return False


def create_pot(max_radius, height, wall_thickness):
    """Create a Pot/Vase using Revolve."""
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        sketch = root.sketches.add(root.xZConstructionPlane) # Front plane
        sketch.name = "Pot_Profile"
        
        # Dimensions in cm
        r_base = (max_radius * 0.6) / 10.0
        r_lip = (max_radius) / 10.0
        h = height / 10.0
        t = wall_thickness / 10.0
        
        # Draw outer profile (Line - Arc - Line)
        lines = sketch.sketchCurves.sketchLines
        p_center = adsk.core.Point3D.create(0, 0, 0)
        p_base_edge = adsk.core.Point3D.create(r_base, 0, 0)
        p_lip_edge = adsk.core.Point3D.create(r_lip, h, 0)
        p_top_inner = adsk.core.Point3D.create(r_lip - t, h, 0)
        p_base_inner = adsk.core.Point3D.create(r_base - t, t, 0) # Floor thickness
        p_center_inner = adsk.core.Point3D.create(0, t, 0)
        
        # Base
        lines.addByTwoPoints(p_center, p_base_edge)
        # Side Spline (Approximated by Arc for simplicity and robustness)
        # Using 3-point arc for slight curvature
        mid_x = (r_base + r_lip) / 2.0 + (r_lip * 0.2) # Bulge out
        mid_y = h / 2.0
        p_mid = adsk.core.Point3D.create(mid_x, mid_y, 0)
        
        arcs = sketch.sketchCurves.sketchArcs
        outer_arc = arcs.addByThreePoints(p_base_edge, p_mid, p_lip_edge)
        
        # Lip top
        lines.addByTwoPoints(p_lip_edge, p_top_inner)
        
        # Inner Wall (Offset or manual) - Manual for closed profile validity
        # Simple inner straight line for simplicity or offset loop
        # Let's do straight inner wall for robustness
        lines.addByTwoPoints(p_top_inner, p_base_inner)
        lines.addByTwoPoints(p_base_inner, p_center_inner)
        lines.addByTwoPoints(p_center_inner, p_center) # Close at center axis
        
        # Revolve
        prof = sketch.profiles.item(0)
        revolves = root.features.revolveFeatures
        rev_input = revolves.createInput(prof, root.yConstructionAxis, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        
        angle = adsk.core.ValueInput.createByReal(math.pi * 2)
        rev_input.setAngleExtent(False, angle)
        
        feat = revolves.add(rev_input)
        feat.bodies.item(0).name = "Pot"
        _record_new_bodies([feat.bodies.item(0)])
        return True
    except:
        ui.messageBox("Error in create_pot:\n{}".format(traceback.format_exc()))
        return False


def create_glass(radius, height, wall_thickness):
    """Create a drinking glass using Extrude + Shell."""
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        # 1. Cylinder
        sketch = root.sketches.add(root.xYConstructionPlane)
        sketch.name = "Glass_Base"
        sketch.sketchCurves.sketchCircles.addByCenterRadius(adsk.core.Point3D.create(0,0,0), radius / 10.0)
        
        prof = sketch.profiles.item(0)
        extrudes = root.features.extrudeFeatures
        ext_in = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        dist = adsk.core.ValueInput.createByReal(height / 10.0)
        ext_in.setDistanceExtent(False, dist)
        
        ext = extrudes.add(ext_in)
        body = ext.bodies.item(0)
        body.name = "Glass"
        
        # 2. Shell (Hollow out top face)
        shells = root.features.shellFeatures
        col = adsk.core.ObjectCollection.create()
        
        # Find top face
        top_face, _ = _get_top_face_and_body_center(body)
        if not top_face: return False
        
        col.add(top_face)
        shell_in = shells.createInput(col, False)
        shell_in.insideThickness = adsk.core.ValueInput.createByReal(wall_thickness / 10.0)
        shells.add(shell_in)
        
        _record_new_bodies([body])
        return True
    except:
        ui.messageBox("Error in create_glass:\n{}".format(traceback.format_exc()))
        return False


def create_bolt(diameter_mm, length_mm, head_type='hex'):
    """
    Create a detailed Bolt/Screw.
    Uses Coordinate-Based Construction Planes for guaranteed alignment.
    Orientation: Head sits on XY plane (Z=0), Shank goes DOWN (Negative Z).
    """
    try:
        design, root = _get_design_and_root()
        if not design: return False
        
        # --- ISO Parameters ---
        d = float(diameter_mm)
        l = float(length_mm)
        if d < 3.0: d = 3.0
        
        if head_type.lower() == 'socket':
            head_dia = d * 1.5
            head_height = d
            socket_size = d * 0.8 
            socket_depth = d * 0.5
        else:
            head_dia = d * 1.6  
            head_height = d * 0.7 
            flat_width = d * 1.5 
        
        # 1. HEAD GENERATION (Extrude UP +Z from XY Plane)
        # ------------------------------------------------
        sketch_head = root.sketches.add(root.xYConstructionPlane)
        sketch_head.name = f"{head_type}_Head_Profile"
        
        if head_type.lower() == 'socket':
            sketch_head.sketchCurves.sketchCircles.addByCenterRadius(
                adsk.core.Point3D.create(0,0,0), (head_dia / 2.0) / 10.0
            )
        else:
            # Hex Head - Explicit Lines
            pts = []
            import math
            r = (head_dia / 2.0) / 10.0
            for i in range(6):
                angle = i * (2 * math.pi / 6)
                pts.append(adsk.core.Point3D.create(r * math.cos(angle), r * math.sin(angle), 0))
            
            lines = sketch_head.sketchCurves.sketchLines
            for i in range(6):
                lines.addByTwoPoints(pts[i], pts[(i+1)%6])

        extrudes = root.features.extrudeFeatures
        prof_head = sketch_head.profiles.item(0)
        ext_head_in = extrudes.createInput(prof_head, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        
        # Extrude UP (+Z)
        dist_head = adsk.core.ValueInput.createByReal(head_height / 10.0)
        ext_head_in.setDistanceExtent(False, dist_head)
        ext_head = extrudes.add(ext_head_in)
        body = ext_head.bodies.item(0)
        body.name = f"{head_type.title()} Bolt M{int(d)}"
        
        # 2. SOCKET CUT (Top of Head)
        # ---------------------------
        if head_type.lower() == 'socket':
            # Create offset plane at Top of Head (Z = +head_height)
            planes = root.constructionPlanes
            plane_input = planes.createInput()
            offset_val = adsk.core.ValueInput.createByReal(head_height / 10.0)
            plane_input.setByOffset(root.xYConstructionPlane, offset_val)
            top_plane = planes.add(plane_input)
            top_plane.isLightBulbOn = False # Hide the plane
            
            sock_sketch = root.sketches.add(top_plane)
            
            # Draw Hexagon
            pts = []
            r_sock = (socket_size / 2.0) / 10.0
            for i in range(6):
                angle = i * (2 * math.pi / 6)
                pts.append(adsk.core.Point3D.create(r_sock * math.cos(angle), r_sock * math.sin(angle), 0))
            
            lines = sock_sketch.sketchCurves.sketchLines
            for i in range(6):
                lines.addByTwoPoints(pts[i], pts[(i+1)%6])

            sock_prof = sock_sketch.profiles.item(0)
            ext_sock = extrudes.createInput(sock_prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
            dist_sock = adsk.core.ValueInput.createByReal(-socket_depth / 10.0) # Cut DOWN
            ext_sock.setDistanceExtent(False, dist_sock)
            extrudes.add(ext_sock)

        # 3. SHANK GENERATION (Extrude DOWN -Z from XY Plane)
        # ---------------------------------------------------
        # We reuse the XY plane. This guarantees it centers on (0,0,0) and extrudes away from the head.
        shank_sketch = root.sketches.add(root.xYConstructionPlane)
        shank_sketch.sketchCurves.sketchCircles.addByCenterRadius(
            adsk.core.Point3D.create(0,0,0), (d / 2.0) / 10.0
        )
        
        shank_prof = shank_sketch.profiles.item(0)
        ext_shank_in = extrudes.createInput(shank_prof, adsk.fusion.FeatureOperations.JoinFeatureOperation)
        
        # Extrude DOWN (-Z) for length l
        dist_shank = adsk.core.ValueInput.createByReal(-l / 10.0)
        ext_shank_in.setDistanceExtent(False, dist_shank)
        extrudes.add(ext_shank_in)
        
        # 4. THREADS (Modeled)
        # --------------------
        try:
            threads = root.features.threadFeatures
            shank_face = None
            target_r = (d / 2.0) / 10.0
            
            # Robust Face Finder: Find Cylinder Face with Correct Radius and Center roughly at Origin
            for f in body.faces:
                if f.geometry.objectType == adsk.core.Cylinder.classType():
                    if abs(f.geometry.radius - target_r) < 0.005:
                        # Additional check: Make sure it's the long shank, not a small fillet (if we had them)
                        if f.area > (target_r * target_r): # Basic sanity check
                            shank_face = f
                            break
            
            if shank_face:
                # Triple-Fallback Strategy for Thread Designation
                designation = None
                thread_info = None
                
                # Strategy 1: Ask Fusion (Best)
                try:
                    t_query = threads.threadDataQuery
                    fam_id = "ISO Metric Profile"
                    query_res = t_query.recommendThreadData(d / 10.0, False, fam_id) # False = External
                    designation = query_res[0]
                    thread_info = threads.createThreadInfo(False, fam_id, designation)
                except:
                    pass
                
                # Strategy 2: Manual Map (Robust)
                if not thread_info:
                    try:
                        pitch_map = {3:0.5, 4:0.7, 5:0.8, 6:1.0, 8:1.25, 10:1.5, 12:1.75, 14:2.0, 16:2.0, 20:2.5}
                        pitch = pitch_map.get(int(d), 1.5)
                        designation = f"M{int(d)}x{pitch}"
                        thread_info = threads.createThreadInfo(False, "ISO Metric Profile", designation)
                    except:
                        pass
                
                # Strategy 3: Basic Name (Last Resort)
                if not thread_info:
                     try:
                        designation = f"M{int(d)}"
                        thread_info = threads.createThreadInfo(False, "ISO Metric Profile", designation)
                     except:
                        pass

                if thread_info:
                    try:
                        thread_in = threads.createInput(shank_face, thread_info)
                        thread_in.isFullLength = True
                        thread_in.isModeled = True
                        threads.add(thread_in)
                    except:
                        ui.messageBox(f"Warning: Thread geometry failed for {designation}")
                        
        except Exception as e:
             ui.messageBox(f"Warning: Thread error: {e}")
            
        _record_new_bodies([body])
        return True
    except:
         ui.messageBox("Error in create_bolt:\n{}".format(traceback.format_exc()))
         return False


def handle_chat(prompt: str, mode: str, msg_id: str = None) -> str:
    """
    Called from HTML when user sends a message.

    - Guide: just return AI text.
    - Agent: JSON -> select action -> confirm -> run geometry.
    """
    global _last_processed_msg_id
    if msg_id and msg_id == _last_processed_msg_id:
        # Return None to signal that this result should be ignored by the handler
        return None
    
    if msg_id:
        _last_processed_msg_id = msg_id

    normalized_prompt = _normalize_prompt(prompt, mode)

    try:
        ai_reply = call_ai_openai(normalized_prompt, mode)
    except Exception as e:
        return f"AI Error: {e}"

    if mode == 'Guide':
        return ai_reply

    # Agent mode: expect JSON
    # Clean the response first
    cleaned_reply = ai_reply.strip()
    # Remove markdown code blocks if present
    if "```" in cleaned_reply:
         import re
         # Try to extract content between ```json and ``` or just ``` and ```
         match = re.search(r'```(?:json)?(.*?)```', cleaned_reply, re.DOTALL)
         if match:
             cleaned_reply = match.group(1).strip()
    
    # Remove any text AFTER the last closing brace '}'
    last_brace_idx = cleaned_reply.rfind('}')
    if last_brace_idx != -1:
        cleaned_reply = cleaned_reply[:last_brace_idx+1]
        
    try:
        data = json.loads(cleaned_reply)
    except Exception as e_json:
        # Try lenient parsing (handle single quotes, math expressions)
        try:
            import ast
            # Only try safely if it looks like a dict
            if cleaned_reply.startswith('{') and cleaned_reply.endswith('}'):
                 data = ast.literal_eval(cleaned_reply)
            else:
                 raise ValueError("Not a dictionary string")
        except:
             # Final attempt: JSON might be truncated.
             # If the error is expecting delimiter at the end, maybe we can append '}'
             try:
                 data = json.loads(cleaned_reply + '}')
             except:
                try:
                    data = json.loads(cleaned_reply + '"}')
                except:
                    return "AI returned invalid JSON:\n" + ai_reply + "\nError: " + str(e_json)

    if isinstance(data, dict) and 'error' in data:
        return "AI limitation: " + str(data.get('error'))

    action = data.get('action')
    params = data.get('parameters', {})

    if not action:
        return "AI JSON missing 'action' field."
    if not isinstance(params, dict):
        return "AI JSON 'parameters' must be an object."

    try:
        # ----------------- create_box -----------------
        if action == 'create_box':
            L = float(params.get('length_mm', 10))
            W = float(params.get('width_mm', 10))
            H = float(params.get('height_mm', 10))
            
            # Check for relative positioning
            relative_to = params.get('relative_to') or params.get('body_name')
            direction = params.get('direction')
            
            if relative_to and direction:
                # Calculate position relative to named body
                x, y, z = calculate_relative_position(relative_to, direction, L, W, H)
            else:
                # Use absolute position
                x = float(params.get('x_pos', 0))
                y = float(params.get('y_pos', 0))
                z = float(params.get('z_pos', 0))

            ok = create_box(L, W, H, x, y, z)
            
            if relative_to:
                return f"Box {L}x{W}x{H}mm created {direction} {relative_to}" if ok else "Failed."
            else:
                pos_str = f" at ({x},{y},{z})" if (x != 0 or y != 0 or z != 0) else ""
                return f"Box {L}x{W}x{H}mm created{pos_str}" if ok else "Failed to create box."

        # --------------- create_box_on_top_of_last_body ---------------
        elif action == 'create_box_on_top_of_last_body':
            L = float(params.get('length_mm', 10))
            W = float(params.get('width_mm', 10))
            H = float(params.get('height_mm', 10))

            ok = create_box_on_top_of_last_body(L, W, H)
            return "Box created on top of last body." if ok else "Failed to create stacked box."

        # ----------------- create_cylinder -----------------
        elif action == 'create_cylinder':
            D = float(params.get('diameter_mm', 10))
            H = float(params.get('height_mm', 20))
            
            # Check for relative positioning
            relative_to = params.get('relative_to') or params.get('body_name')
            direction = params.get('direction')
            
            if relative_to and direction:
                # Calculate position relative to named body (cylinder uses diameter as both length and width)
                x, y, z = calculate_relative_position(relative_to, direction, D, D, H)
            else:
                x = float(params.get('x_pos', 0))
                y = float(params.get('y_pos', 0))
                z = float(params.get('z_pos', 0))

            ok = create_cylinder(D, H, x, y, z)
            
            if relative_to:
                return f"Cylinder Ø{D}x{H}mm created {direction} {relative_to}" if ok else "Failed."
            else:
                pos_str = f" at ({x},{y},{z})" if (x != 0 or y != 0 or z != 0) else ""
                return f"Cylinder Ø{D}x{H}mm created{pos_str}" if ok else "Failed to create cylinder."

        # ------------- create_cylinder_on_top_of_last_body -------------
        elif action == 'create_cylinder_on_top_of_last_body':
            D = float(params.get('diameter_mm', 10))
            H = float(params.get('height_mm', 20))

            ok = create_cylinder_on_top_of_last_body(D, H)
            return "Cylinder created on top of last body." if ok else "Failed to create stacked cylinder."

        # ----------------- create_triangular_prism -----------------
        elif action == 'create_triangular_prism':
            L = float(params.get('length_mm', 10))
            W = float(params.get('width_mm', 10))
            H = float(params.get('height_mm', 10))
            
            # Check for relative positioning
            relative_to = params.get('relative_to') or params.get('body_name')
            direction = params.get('direction')
            
            if relative_to and direction:
                x, y, z = calculate_relative_position(relative_to, direction, L, W, H)
            else:
                x = float(params.get('x_pos', 0))
                y = float(params.get('y_pos', 0))
                z = float(params.get('z_pos', 0))

            ok = create_triangular_prism(L, W, H, x, y, z)
            
            if relative_to:
                return f"Triangular Prism {L}x{W}x{H}mm created {direction} {relative_to}" if ok else "Failed."
            else:
                pos_str = f" at ({x},{y},{z})" if (x != 0 or y != 0 or z != 0) else ""
                return f"Triangular Prism {L}x{W}x{H}mm created{pos_str}" if ok else "Failed to create triangular prism."

        elif action == 'create_cylinders_on_corners':
            D = float(params.get('diameter_mm', 10))
            H = float(params.get('height_mm', 20))
            name = params.get('target_body_name')
            
            ok = create_cylinders_on_corners(D, H, name)
            return f"Created 4 cylinders (Ø{D}x{H}) at corners." if ok else "Failed to create all cylinders."

        # -------- create_square_with_center_hole --------
        elif action == 'create_square_with_center_hole':
            side = float(params.get('side_mm', 10))
            T = float(params.get('thickness_mm', 5))
            Hd = float(params.get('hole_diameter_mm', 5))

            ok = create_square_with_center_hole(side, T, Hd)
            return f"Created square {side} x {side} x {T} mm with center hole Ø{Hd} mm." if ok else "Failed to create square."

        # -------- create_plate_with_holes --------
        elif action == 'create_plate_with_holes':
            L = float(params.get('length_mm', 100))
            W = float(params.get('width_mm', 80))
            T = float(params.get('thickness_mm', 10))
            Hd = float(params.get('hole_diameter_mm', 6))

            ok = create_plate_with_holes(L, W, T, Hd)
            return f"Created plate {L} x {W} x {T} mm with corner holes Ø{Hd} mm." if ok else "Failed to create plate."

        # -------- fillet/chamfer/shell/hole/undo --------
        elif action == 'add_fillet_bodies':
            R = float(params.get('radius_mm', 2))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = add_fillet_bodies(R, scope, body_name)
            return "Fillet applied." if ok else "Failed to fillet bodies."

        elif action == 'add_chamfer_bodies':
            D = float(params.get('distance_mm', 1))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = add_chamfer_bodies(D, scope, body_name)
            return "Chamfer applied." if ok else "Failed to chamfer bodies."

        elif action == 'shell_bodies':
            T = float(params.get('thickness_mm', 1))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = shell_bodies(T, scope, body_name)
            return "Shell applied." if ok else "Failed to shell bodies."

        elif action == 'drill_hole_bodies_center':
            D = float(params.get('diameter_mm', 5))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = drill_hole_bodies_center(D, scope, body_name)
            return "Center hole(s) drilled." if ok else "Failed to drill hole(s)."

        elif action == 'undo_last_ai_action':
            undo_last_ai_action()
            return "Undid last AI-created geometry."

        # -------- extended operations --------
        elif action == 'extrude_box_op':
            L = float(params.get('length_mm', 10))
            W = float(params.get('width_mm', 10))
            H = float(params.get('height_mm', 10))
            op = params.get('operation', 'new')

            ok = extrude_box_op(L, W, H, op)
            return "Extrude done." if ok else "Failed to extrude."

        elif action == 'move_bodies_translate':
            dx = float(params.get('dx_mm', 0))
            dy = float(params.get('dy_mm', 0))
            dz = float(params.get('dz_mm', 0))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = move_bodies_translate(dx, dy, dz, scope, body_name)
            return "Bodies moved." if ok else "Failed to move bodies."
        
        # ----------------- combine_bodies -----------------
        elif action == 'combine_bodies':
            op = params.get('operation', 'join')
            target_name = params.get('target_name') or params.get('target_body_name')
            tool_name = params.get('tool_name') or params.get('tool_body_name')
            
            ok, msg = combine_bodies(op, target_name, tool_name)
            return msg if ok else f"Failed: {msg}"
        
        # ----------------- split_body -----------------
        elif action == 'split_body':
            body_name = params.get('body_name')
            split_tool_name = params.get('split_tool_name')
            
            if not body_name or not split_tool_name:
                return "Split body requires body_name and split_tool_name"
            
            ok = split_body(body_name, split_tool_name)
            return f"Split {body_name} with {split_tool_name}" if ok else "Failed to split body."
        
        # ----------------- offset_face -----------------
        elif action == 'offset_face':
            body_name = params.get('body_name')
            distance_mm = float(params.get('distance_mm', 5))
            face_direction = params.get('face_direction', 'top')
            
            if not body_name:
                return "Offset face requires body_name"
            
            ok = offset_face(body_name, distance_mm, face_direction)
            return f"Offset {face_direction} face of {body_name} by {distance_mm}mm" if ok else "Failed to offset face."
        
        # ----------------- align_bodies -----------------
        elif action == 'align_bodies':
            source = params.get('source_body')
            target = params.get('target_body')
            alignment = params.get('alignment', 'center')
            
            if not source or not target:
                return "Align bodies requires source_body and target_body"
                
            ok = align_bodies(source, target, alignment)
            return f"Aligned {source} to {target} ({alignment})" if ok else "Failed to align bodies."

        # ----------------- split_body_by_plane -----------------
        elif action == 'split_body_by_plane':
            body_name = params.get('body_name')
            plane = params.get('plane', 'XY')
            offset = float(params.get('offset_mm', 0))
            
            if not body_name:
                return "Split by plane requires body_name"
                
            ok = split_body_by_plane(body_name, plane, offset)
            return f"Split {body_name} by {plane} plane (offset {offset}mm)" if ok else "Failed to split body."

        # ----------------- split_face -----------------
        elif action == 'split_face':
            body_name = params.get('body_name')
            face_direction = params.get('face_direction', 'top')
            
            if not body_name:
                return "Split face requires body_name"
            
            ok = split_face(body_name, face_direction)
            return f"Split {face_direction} face of {body_name}" if ok else "Failed to split face."

        elif action == 'delete_body':
            name = params.get('body_name')
            scope = params.get('scope')
            ok = delete_body(name, scope)
            if name:
                return f"Deleted body '{name}'." if ok else f"Failed to delete body '{name}'."
            elif scope == 'all':
                return "Deleted all bodies." if ok else "Failed to delete bodies."
            else:
                return "Deleted last body." if ok else "Failed to delete body."
            
        # --- Compatibility Actions (Catch AI Hallucinations) ---
        elif action == 'create_box_on_top_of_last_body':
            # 1. Create Box
            L = params.get('length_mm', 50)
            W = params.get('width_mm', 50)
            H = params.get('height_mm', 50)
            ok = create_box(L, W, H)
            if not ok: return "Failed to create box."
            
            # 2. Align to previous body
            # The newly created box is now the 'last' body, so we need to valid target (the one before it)
            # Simplified: just use align_bodies with scope='last_two'? No, align_bodies takes names.
            # We will use special internal logic or just rely on manual move if we can't find names.
            # Getting names is tricky. Let's try to get last 2 bodies.
            design, root = _get_design_and_root()
            if root.occurrences.count + root.bRepBodies.count < 2:
                 return "Created box, but nothing to place it on top of."
            
            # Assuming bodies are in root.bRepBodies for simplicity in this script
            # In complex designs this might fail, but for chat context it's okay.
            cnt = root.bRepBodies.count
            if cnt >= 2:
                source = root.bRepBodies.item(cnt-1).name
                target = root.bRepBodies.item(cnt-2).name
                align_bodies(source, target, 'stack_top')
                return f"Created {L}x{W}x{H} box on top of {target}."
            return "Created box."

        elif action == 'create_cylinder_on_top_of_last_body':
            d = params.get('diameter_mm', 50)
            h = params.get('height_mm', 50)
            ok = create_cylinder(d/2.0, h) # Note: create_cylinder takes RADIUS
            if not ok: return "Failed to create cylinder."
            
            # Align
            design, root = _get_design_and_root()
            cnt = root.bRepBodies.count
            if cnt >= 2:
                source = root.bRepBodies.item(cnt-1).name
                target = root.bRepBodies.item(cnt-2).name
                align_bodies(source, target, 'stack_top')
                return f"Created cylinder on top of {target}."
            return "Created cylinder."

        elif action == 'create_cone_on_top_of_last_body':
            b_d = params.get('base_diameter_mm', 50)
            t_d = params.get('top_diameter_mm', 0)
            h = params.get('height_mm', 50)
            ok = create_cone(b_d, t_d, h)
            if not ok: return "Failed to create cone."
             
            # Align
            design, root = _get_design_and_root()
            cnt = root.bRepBodies.count
            if cnt >= 2:
                source = root.bRepBodies.item(cnt-1).name
                target = root.bRepBodies.item(cnt-2).name
                align_bodies(source, target, 'stack_top')
                return f"Created cone on top of {target}."
            return "Created cone."

        elif action == 'get_help':
            return get_help()

        elif action == 'create_hole_simple':
            d = float(params.get('diameter_mm', 5))
            depth = float(params.get('depth_mm', 5))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = create_hole_simple(d, depth, scope, body_name)
            return "Holes created." if ok else "Failed to create holes."

        elif action == 'mirror_bodies':
            plane = params.get('plane', 'YZ')
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = mirror_bodies(scope, plane, body_name)
            return "Bodies mirrored." if ok else "Failed to mirror bodies."

        elif action == 'offset_top_face':
            dist = float(params.get('distance_mm', 1))
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')

            ok = offset_top_face(dist, scope, body_name)
            return "Faces offset." if ok else "Failed to offset faces."

        elif action == 'measure_bounding_box':
            scope = params.get('scope', 'all')
            body_name = params.get('body_name')
            return measure_bounding_box(scope, body_name)

        elif action == 'create_square_with_four_holes_offset':
            side = float(params.get('side_mm', 10))
            T = float(params.get('thickness_mm', 5))
            Hd = float(params.get('hole_diameter_mm', 3))
            offset = float(params.get('hole_offset_mm', side / 4.0))

            ok = create_square_with_four_holes_offset(side, T, Hd, offset)
            return "Square with 4 holes created." if ok else "Failed to create square with holes."

        # -------- Advanced Shapes --------
        elif action == 'create_sphere':
            radius = float(params.get('radius_mm', 10))
            ok = create_sphere(radius)
            return f"Created sphere with radius {radius} mm." if ok else "Failed to create sphere."

        elif action == 'create_cone':
            base_d = float(params.get('base_diameter_mm', 20))
            top_d = float(params.get('top_diameter_mm', 0))
            height = float(params.get('height_mm', 30))
            ok = create_cone(base_d, top_d, height)
            return f"Created cone: base Ø{base_d} mm, top Ø{top_d} mm, height {height} mm." if ok else "Failed to create cone."

        elif action == 'create_torus':
            major_r = float(params.get('major_radius_mm', 20))
            minor_r = float(params.get('minor_radius_mm', 5))
            ok = create_torus(major_r, minor_r)
            return f"Created torus: major radius {major_r} mm, minor radius {minor_r} mm." if ok else "Failed to create torus."

        elif action == 'create_pyramid':
            base_size = float(params.get('base_size_mm', 20))
            height = float(params.get('height_mm', 30))
            sides = int(params.get('sides', 4))
            ok = create_pyramid(base_size, height, sides)
            return f"Created pyramid: base {base_size} mm, height {height} mm, sides {sides}." if ok else "Failed to create pyramid."

        elif action == 'create_pipe':
            od = float(params.get('outer_diameter_mm', 20))
            id_ = float(params.get('inner_diameter_mm', 15))
            height = float(params.get('height_mm', 50))
            ok = create_pipe(od, id_, height)
            return f"Created pipe: OD {od} mm, ID {id_} mm, height {height} mm." if ok else "Failed to create pipe."

        elif action == 'create_spur_gear':
            num_teeth = int(params.get('num_teeth', 20))
            module = float(params.get('module_mm', 2.0))
            thickness = float(params.get('thickness_mm', 10.0))
            hole_d = float(params.get('center_hole_d_mm', 0.0))
            ok = create_spur_gear(num_teeth, module, thickness, hole_d)
            return f"Created spur gear with {num_teeth} teeth, module {module}." if ok else "Failed to create spur gear."

        elif action == 'create_car_chassis':
            L = float(params.get('length_mm', 100))
            W = float(params.get('width_mm', 60))
            H = float(params.get('height_mm', 30))
            wheels = int(params.get('wheel_count', 4))
            wd = float(params.get('wheel_diameter_mm', 30))
            ww = float(params.get('wheel_width_mm', 10))
            curve = float(params.get('curve_radius_mm', 0))
            
            ok = create_car_chassis(L, W, H, wheels, wd, ww, curve)
            return f"Created car chassis {L}x{W}x{H} with {wheels} wheels." if ok else "Failed to create chassis."

        elif action == 'create_pot':
            r = float(params.get('radius_mm', 50))
            h = float(params.get('height_mm', 80))
            t = float(params.get('thickness_mm', 3))
            ok = create_pot(r, h, t)
            return f"Created pot (r={r}, h={h})." if ok else "Failed to create pot."

        elif action == 'create_glass':
            r = float(params.get('radius_mm', 40))
            h = float(params.get('height_mm', 100))
            t = float(params.get('thickness_mm', 2))
            ok = create_glass(r, h, t)
            return f"Created glass (r={r}, h={h})." if ok else "Failed to create glass."

        elif action == 'create_bolt':
            # "head_style" / "type" can be passed by AI
            h_type = params.get('head_type', 'hex')
            d = float(params.get('diameter_mm', 10))
            l = float(params.get('length_mm', 40))
            
            ok = create_bolt(d, l, h_type)
            return f"Created {h_type} bolt (M{d} x {l})." if ok else "Failed to create bolt."

        elif action == 'ask_user':
            return "AI Question: " + str(params.get('question', 'Please provide more details.'))

        # ============= IMAGE-TO-3D FEATURES =============
        elif action == 'create_3d_text':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            text = params.get('text', 'TEXT')
            height_mm = float(params.get('height_mm', 10))
            extrude_height_mm = float(params.get('extrude_height_mm', 5))
            font = params.get('font', 'Arial')
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {
                'design': design,
                'root': root,
                'choose_profile': _choose_profile_by_area
            }
            
            result = image_to_3d_features._create_3d_text_from_image(context, params)
            
            if result.get('ok'):
                # Track created bodies
                bodies = result.get('created_bodies', [])
                _record_new_bodies(bodies)
                return result.get('message', f"Created 3D text '{text}'")
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'create_embossed_logo':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {
                'design': design,
                'root': root,
                'choose_profile': _choose_profile_by_area
            }
            
            result = image_to_3d_features._create_embossed_logo_from_sketch(context, params)
            
            if result.get('ok'):
                bodies = result.get('created_bodies', [])
                _record_new_bodies(bodies)
                return result.get('message', 'Created embossed logo')
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'create_lithophane':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No  active design."
            
            context = {
                'design': design,
                'root': root,
                'choose_profile': _choose_profile_by_area
            }
            
            result = image_to_3d_features._create_lithophane_from_image(context, params)
            
            if result.get('ok'):
                bodies = result.get('created_bodies', [])
                _record_new_bodies(bodies)
                # Return full message with instructions
                msg = result.get('message', 'Created lithophane base')
                if 'next_steps' in result:
                    msg += "\\n\\nNext steps:\\n" + "\\n".join(result['next_steps'])
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'create_qr_code_3d':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {
                'design': design,
                'root': root,
                'choose_profile': _choose_profile_by_area
            }
            
            result = image_to_3d_features._create_qr_code_3d(context, params)
            
            if result.get('ok'):
                bodies = result.get('created_bodies', [])
                _record_new_bodies(bodies)
                # Return message with workflow instructions
                msg = result.get('message', 'Created QR code base')
                if 'qr_workflow' in result:
                    msg += "\\n\\n" + "\\n".join(result['qr_workflow'][:10])  # First 10 lines
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'insert_image_canvas':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {'design': design, 'root': root}
            result = image_to_3d_features._insert_image_canvas(context, params)
            
            if result.get('ok'):
                msg = result.get('message', 'Image canvas created')
                if 'instructions' in result:
                    msg += "\\n\\n" + "\\n".join(result['instructions'])
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'import_svg':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {'design': design, 'root': root}
            result = image_to_3d_features._import_svg_as_sketch(context, params)
            
            if result.get('ok'):
                msg = result.get('message', 'SVG import ready')
                if 'instructions' in result:
                    msg += "\\n\\n" + "\\n".join(result['instructions'])
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'import_dxf':
            if not image_to_3d_features:
                return "Image-to-3D features module not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {'design': design, 'root': root}
            result = image_to_3d_features._import_dxf_as_sketch(context, params)
            
            if result.get('ok'):
                msg = result.get('message', 'DXF import helper')
                if 'instructions' in result:
                    msg += "\\n\\n" + "\\n".join(result['instructions'][:10])
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        # ============= NATIVE IMAGE PROCESSING =============
        elif action == 'trace_with_salvador':
            if not native_image_processor:
                return "Native image processor not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {'design': design, 'root': root}
            action_type = params.get('action', 'trace')
            params['action'] = action_type
            
            result = native_image_processor.guide_project_salvador_workflow(context, params)
            
            if result.get('ok'):
                msg = result.get('message', 'Salvador guide')
                if 'workflow' in result:
                    msg += "\\n\\n" + "\\n".join(result['workflow'])
                elif 'steps' in result:
                    msg += "\\n\\n" + "\\n".join(result['steps'])
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        elif action == 'install_salvador':
            if not native_image_processor:
                return "Native image processor not available."
            
            design, root = _get_design_and_root()
            context = {'design': design, 'root': root}
            params['action'] = 'install'
            
            result = native_image_processor.guide_project_salvador_workflow(context, params)
            
            if result.get('ok'):
                msg = result.get('message', 'Salvador installation')
                if 'steps' in result:
                    msg += "\\n\\n" + "\\n".join(result['steps'])
                return msg
            else:
                return "Failed: " + result.get('message', 'Unknown error')
        
        # ============= OFFLINE IMAGE CONVERTER =============
        elif action == 'convert_image_offline':
            if not pure_image_converter:
                return "Pure image converter not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {
                'design': design,
                'root': root,
                'choose_profile': _choose_profile_by_area
            }
            
            result = pure_image_converter.convert_pixels_to_3d(context, params)
            
            if result.get('ok'):
                bodies = result.get('created_bodies', [])
                _record_new_bodies(bodies)
                msg = result.get('message', 'Image converted to 3D')
                if 'stats' in result:
                    stats = result['stats']
                    msg += f"\\n\\nStats: {stats.get('image_size', 'N/A')} image → {stats.get('pixels_converted', '?')} shapes"
                return msg
            else:
                msg = "Failed: " + result.get('message', 'Unknown error')
                if 'help' in result:
                    msg += "\\n\\n" + "\\n".join(result['help'][:10])
                return msg
        
        # ============= ONLINE IMAGE CONVERTER =============
        elif action == 'convert_image_online':
            if not online_image_converter:
                return "Online image converter not available."
            
            design, root = _get_design_and_root()
            if not design:
                return "No active design."
            
            context = {'design': design, 'root': root}
            
            result = online_image_converter.convert_image_online(context, params)
            
            if result.get('ok'):
                bodies = result.get('created_bodies', [])
                _record_new_bodies(bodies)
                return result.get('message', 'Online image conversion successful')
            else:
                return "Failed: " + result.get('message', 'Unknown error')


        else:
            return "AI requested unknown action: " + str(action)

    except Exception as e:
        return f"Error while applying action '{action}': {e}"


# -----------------------------------------------------------------------------
# Observer (Real-time Watcher)
# -----------------------------------------------------------------------------

class MyCommandStartingHandler(adsk.core.ApplicationCommandEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            cmd_def = args.commandDefinition
            cmd_id = cmd_def.id
            
            # Simple logging/observer logic
            # If we are in a lesson, check if this is the right tool
            if progress_tracker:
                current_tool = progress_tracker.get_current_tool()
                if current_tool:
                    # Mapping generic tool names to Fusion Command IDs (simplified)
                    # Real implementation needs a comprehensive map
                    tool_map = {
                        'sketch_line': 'SketchCreateLineCmd',
                        'sketch_circle': 'SketchCircleCenterDiameterCmd',
                        'sketch_rectangle': 'SketchTwoPointRectangleCmd',
                        'extrude': 'ExtrudeFeatCmd',
                        'fillet': 'FilletCommand',
                        'shell': 'ShellCommand',
                        'revolve': 'RevolveFeatureCmd'
                    }
                    
                    expected_id = tool_map.get(current_tool)
                    
                    # Notify palette
                    palette = ui.palettes.itemById(PALETTE_ID)
                    if palette:
                        # logic to give feedback
                        feedback = ""
                        if expected_id and cmd_id == expected_id:
                            feedback = f"✅ Good job! You selected the {current_tool.replace('sketch_', '').title()} tool."
                        elif expected_id and cmd_id in tool_map.values() and cmd_id != expected_id:
                            # Only warn if they pick a DIFFERENT modeling tool
                            feedback = f"ℹ️ You picked '{cmd_def.name}', but for this lesson try using '{format_tool_name(current_tool)}'."
                        
                        if feedback:
                            # Use executeJavaScript + postMessage for reliability
                            msg = {
                                'action': 'live_suggestion',
                                'error_type': 'command_feedback',
                                'message': feedback
                            }
                            js = f"window.postMessage({json.dumps(msg)}, '*')"
                            palette.executeJavaScript(js)
                            
                            # Also log to observer history
                            log_msg = {'action': 'observer_message', 'message': feedback}
                            palette.executeJavaScript(f"window.postMessage({json.dumps(log_msg)}, '*')")

        except:
            pass # Don't block UI on error

def format_tool_name(tool_id):
    if not tool_id: return ""
    return tool_id.replace('_', ' ').title()

# -----------------------------------------------------------------------------
# Palette / HTML bridge
# -----------------------------------------------------------------------------

class MyHtmlHandler(adsk.core.HTMLEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            html_args = adsk.core.HTMLEventArgs.cast(args)
            action = html_args.action
            data = html_args.data
            
            # Handle Chat Actions
            if action == 'chat':
                payload = json.loads(data)
                prompt = payload.get('prompt', '')
                mode = payload.get('mode', 'Guide')
                msg_id = payload.get('msg_id')
                result_text = handle_chat(prompt, mode, msg_id)
                
                if result_text is not None:
                    # Enforce JSON string for frontend parsing
                    html_args.returnData = json.dumps(result_text)

            # Handle Image Upload
            elif action == 'image_upload':
                 html_args.returnData = "Image received. Analyzed metadata."

            # Handle Voice Recording Toggle (Server-Side)
            elif action == 'toggleVoiceRecording':
                if not voice_recorder_inst:
                    start_learning_system()
                
                payload = json.loads(data)
                active = payload.get('active', False)
                
                if voice_recorder_inst:
                    if active:
                        # User wants to start - run in background thread to avoid freezing UI
                        # Capture state ON MAIN THREAD
                        state = None
                        if workspace_observer:
                            state = workspace_observer.capture_workspace_state()
                            
                        import threading
                        palette = ui.palettes.itemById(PALETTE_ID)
                        t = threading.Thread(target=voice_processing_thread, args=(palette, state))
                        t.start()
                        
                        html_args.returnData = json.dumps({"active": True, "is_recording": True})
                    else:
                        # User wants to stop manually
                        voice_recorder_inst.stop()
                        html_args.returnData = json.dumps({"active": False, "is_recording": False})

            # Handle Learning System Actions
            elif action in ['getProgress', 'getCurriculum', 'getLesson', 'getExercises', 'getTest', 'startTool', 'completeLesson', 'validateWork', 'submitExercise', 'submitQuiz', 'submitTest']:
                if not curriculum:
                     start_learning_system() # Lazy init
                
                response = handle_learning_action(action, data)
                html_args.returnData = json.dumps(response)

            elif action == 'open_learning_mode':
                html_args.returnData = json.dumps({"action": "switch_tab", "tab": "learning"})

            # Handle Sustainability Actions
            elif action == 'getSustainabilityStats':
                if not sustainability_calculator:
                    start_learning_system() # Lazy init for now
                
                if sustainability_calculator:
                    stats = sustainability_calculator.calculate_stats()
                    html_args.returnData = json.dumps(stats)
                else:
                    html_args.returnData = json.dumps({"ok": False, "error": "Module not loaded"})

            elif action == 'setSustainabilityMaterial':
                if not sustainability_calculator:
                    start_learning_system()
                
                payload = json.loads(data)
                material = payload.get('material', 'Steel')
                if sustainability_calculator:
                    sustainability_calculator.set_material(material)
                    # Return new stats immediately
                    stats = sustainability_calculator.calculate_stats()
                    html_args.returnData = json.dumps(stats)

        except:
             ui.messageBox("HTML event error:\n{}".format(traceback.format_exc()))

# Initialize globals for learning system
instruction_generator = None
real_workspace_observer = None
voice_recorder_inst = None

def voice_processing_thread(palette_ignored, state):
    """Refined thread for handling voice - uses CustomEvent for thread safety"""
    try:
        if not voice_recorder_inst or not instruction_generator:
            return

        app = adsk.core.Application.get()
        def send_safe(action, payload_str):
            try:
                # Package as a JSON string and send via executeJavaScript via CustomEvent
                # This ensures it hits the window.message listener in ai_palette.html
                msg = json.dumps({'action': action, 'data': payload_str})
                js = f"window.postMessage({json.dumps(msg)}, '*');"
                info = json.dumps({'action': 'execute_js', 'payload': js})
                app.fireCustomEvent(VOICE_EVENT_ID, info)
            except:
                pass

        # Define callback to stream audio levels to UI (Throttled)
        import time
        last_update = [0] 
        
        def level_callback(level):
            current_time = time.time()
            if (current_time - last_update[0] > 0.15):
                last_update[0] = current_time
                send_safe('voiceLevel', json.dumps({'level': level}))
            
        # 1. Record until silence
        path = voice_recorder_inst.record_until_silence(
            silence_threshold=15, 
            silence_duration=1.5, 
            max_duration=7.0, 
            level_callback=level_callback
        )
        
        if not path:
            send_safe('voiceResponse', json.dumps({'text': "Mic Error.", 'auto_resume': True}))
            return

        # 2. Transcribe
        transcribed_text = instruction_generator.transcribe_audio(path)
        
        # Log to chat
        if transcribed_text:
             send_safe('observer_message', json.dumps({'message': f"🎤 Hearing: {transcribed_text}"}))

        # If transcription is empty
        if not transcribed_text or len(transcribed_text.strip()) < 2:
            send_safe('voiceResponse', json.dumps({'text': "I heard silence. Check mic.", 'auto_resume': True}))
            return

        # 3. Ask AI
        reply = instruction_generator.answer_question(transcribed_text, state)
        
        # Parse commands
        import re
        lesson_cmd = None
        match = re.search(r'\[\[LOAD_LESSON:(.*?)\]\]', reply)
        if match:
            lesson_cmd = match.group(1)
            reply = reply.replace(match.group(0), "").strip()
            send_safe('observer_message', json.dumps({'message': f"⚙️ Executing: Load {lesson_cmd}"}))
        
        # 4. Send response
        payload = json.dumps({'text': reply, 'auto_resume': True})
        send_safe('voiceResponse', payload)
            
        if lesson_cmd:
             send_safe('loadLesson', json.dumps({'tool': lesson_cmd}))

    except Exception as e:
        # Fallback error logging
        # We need to re-acquire app/function scope if needed, but app is local
        try:
             info = json.dumps({'action': 'voiceResponse', 'payload': json.dumps({'text': "Error.", 'auto_resume': False})})
             adsk.core.Application.get().fireCustomEvent(VOICE_EVENT_ID, info)
        except:
             pass

VOICE_EVENT_ID = 'fusion_ai_voice_event_v4'
voice_handler = None

class VoiceEventHandler(adsk.core.CustomEventHandler):
    def __init__(self):
        super().__init__()
    def notify(self, args):
        try:
            palette = ui.palettes.itemById(PALETTE_ID)
            if palette:
                data = json.loads(args.additionalInfo)
                if data['action'] == 'execute_js':
                    palette.executeJavaScript(data['payload'])
                else:
                    palette.sendInfoToHTML(data['action'], data['payload'])
        except:
             pass

def start_learning_system():
    global curriculum, progress_tracker, lesson_engine, practice_exercises, validator, test_system
    global instruction_generator, workspace_observer, error_detector, voice_recorder_inst
    global voice_handler
    
    if Curriculum:
        curriculum = Curriculum()
        progress_tracker = ProgressTracker()
        lesson_engine = LessonEngine()
        practice_exercises = PracticeExercises()
        validator = Validator()
        test_system = TestSystem()
        
    if InstructionGenerator:
        instruction_generator = InstructionGenerator()
        
    if ErrorDetector:
        error_detector = ErrorDetector()

    global sustainability_calculator
    if SustainabilityCalculator:
        sustainability_calculator = SustainabilityCalculator()
        
    if WorkspaceObserver:
        # Initialize with callback that sends real-time hints to UI
        workspace_observer = WorkspaceObserver(on_workspace_change)
        
    global last_suggestion_time, last_error_type
    last_suggestion_time = 0
    last_error_type = None
        
    if VoiceRecorder:
        voice_recorder_inst = VoiceRecorder()

    # Register Custom Event for Thread-Safe UI Updates
    try:
        app = adsk.core.Application.get()
        app.unregisterCustomEvent(VOICE_EVENT_ID)
        event = app.registerCustomEvent(VOICE_EVENT_ID)
        if event:
             voice_handler = VoiceEventHandler()
             event.add(voice_handler)
    except:
        pass

def handle_learning_action(action, data_str):
    try:
        data = json.loads(data_str)
    except:
        data = {}

    if action == 'getProgress':
        return progress_tracker.get_progress_summary()
    
    elif action == 'getCurriculum':
        summary = progress_tracker.get_progress_summary()
        return {
            "tools": curriculum.get_all_tools(),
            "mastered_tools": progress_tracker.get_mastered_tools(),
            "current_tool": progress_tracker.get_current_tool(),
            "current_level": progress_tracker.get_current_level(),
            "average_score": summary.get('average_score', 0),
            "tool_scores": progress_tracker.get_all_tool_scores()
        }
    
    elif action == 'getLesson':
        return lesson_engine.get_lesson(data.get('tool_id'))
        
    elif action == 'getExercises':
        return practice_exercises.get_exercises_for_tool(data.get('tool_id'))
        
    elif action == 'startTool':
        progress_tracker.start_tool(data.get('tool_id'))
        return {"success": True}
        
    elif action == 'validateWork':
        criteria = data.get('criteria', {})
        tool_id = data.get('tool_id')
        exercise_id = data.get('exercise_id')
        
        # 1. Perform technical validation
        result = validator.validate_exercise(criteria)
        
        # 2. Update progress if passed
        if result.get('passed', False) and tool_id:
            try:
                score = result.get('score', 0)
                
                # Record the attempt
                if exercise_id:
                    progress_tracker.record_exercise_attempt(tool_id, exercise_id, score, time_seconds=0, passed=True)
                
                # If passed, master the tool (or check if enough exercises are done)
                if score >= 70:
                    progress_tracker.master_tool(tool_id)
                    result['mastered'] = True
                    
                    # Calculate next tool to suggest
                    try:
                        next_tool = curriculum.get_next_tool(tool_id, progress_tracker.get_mastered_tools())
                        if next_tool:
                            result['next_tool_id'] = next_tool['id']
                            result['next_tool_name'] = next_tool['name']
                    except:
                        pass
            except Exception as e:
                result['error'] = f"Progress update failed: {str(e)}"
        
        return result
        
    elif action == 'submitQuiz':
        tool_id = data.get('tool_id')
        score = data.get('score')
        passing_threshold = data.get('passing_threshold', 70)
        result = progress_tracker.submit_quiz_score(tool_id, score, passing_threshold)
        return {"success": True, "result": result}
        
    elif action == 'submitExercise':
        tool_id = data.get('tool_id')
        exercise_id = data.get('exercise_id')
        score = data.get('score')
        progress_tracker.record_exercise_attempt(tool_id, exercise_id, score, time_seconds=0)
        return {"success": True}
        
    elif action == 'submitTest':
        tool_id = data.get('tool_id')
        score = data.get('score')
        passed = score >= 80
        progress_tracker.record_test_attempt(tool_id, score, time_minutes=0, passed=passed)
        if passed:
            progress_tracker.master_tool(tool_id)
        return {"success": True, "passed": passed}


    elif action == 'clearWorkspace':
        try:
            design, root = _get_design_and_root()
            if design:
                # Delete all features (this usually clears the timeline and bodies)
                for i in range(root.features.count - 1, -1, -1):
                    try:
                        root.features.item(i).deleteMe()
                    except:
                        pass
                
                # Delete all sketches
                for i in range(root.sketches.count - 1, -1, -1):
                    try:
                        root.sketches.item(i).deleteMe()
                    except:
                        pass
                
                # Delete all remaining bodies
                for i in range(root.bRepBodies.count - 1, -1, -1):
                    try:
                        root.bRepBodies.item(i).deleteMe()
                    except:
                        pass

                # Delete all construction planes/axes except defaults
                for i in range(root.constructionPlanes.count - 1, -1, -1):
                    try:
                        root.constructionPlanes.item(i).deleteMe()
                    except:
                        pass
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    elif action == 'startMonitoring':
        if workspace_observer:
            ex_id = data.get('exercise_id')
            reqs = data.get('requirements')
            workspace_observer.start_monitoring(ex_id, reqs)
        return {"success": True}
        
    elif action == 'stopMonitoring':
        if workspace_observer:
            workspace_observer.stop_monitoring()
        return {"success": True}
    
    elif action == 'refreshEcoStats':
        # Get material selection from frontend
        material = data.get('material', 'Steel')
        
        # Import and use SustainabilityCalculator
        try:
            from .analysis.sustainability import SustainabilityCalculator
            calc = SustainabilityCalculator()
            calc.set_material(material)
            stats = calc.calculate_stats()
            return stats
        except Exception as e:
            return {"ok": False, "error": str(e)}

    return {"success": True}

def on_workspace_change(state, requirements):
    """Callback from WorkspaceObserver on main thread"""
    global last_suggestion_time, last_error_type
    try:
        if not error_detector or not instruction_generator:
            return
            
        # 0. Check for struggle detection (Adaptive Micro-Lesson)
        if state.get('struggle_detected'):
            struggle_info = state['struggle_detected']
            
            # Generate Micro-Lesson content
            lesson_text = instruction_generator.generate_micro_lesson(struggle_info['tool'])
            
            # Send to UI (Micro-Lesson Style)
            palette = ui.palettes.itemById(PALETTE_ID)
            if palette:
                payload = {
                    'error_type': 'micro_lesson',
                    'message': lesson_text,
                    'tool': struggle_info['tool']
                }
                msg = {
                    'action': 'live_suggestion',
                    'data': json.dumps(payload)
                }
                palette.executeJavaScript(f"window.postMessage({json.dumps(msg)}, '*')")
                return # Priority interrupt: Stop other checks
            
        # 1. Detect errors
        errors = error_detector.detect_errors(state, requirements)
        
        if errors:
            # 2. Get the most severe error
            top_error = errors[0]
            
            # 3. Throttling: Don't repeat same error type within 10 seconds
            import time
            current_time = time.time()
            if top_error['type'] == last_error_type and (current_time - last_suggestion_time) < 10:
                return
            
            # 4. Generate a friendly suggestion
            instruction = instruction_generator.generate_instructions(top_error)
            
            # 5. Update state
            last_suggestion_time = current_time
            last_error_type = top_error['type']
            
            # 6. Send to UI
            palette = ui.palettes.itemById(PALETTE_ID)
            if palette:
                # Wrap in standard format with 'action' and 'data'
                payload = {
                    'error_type': top_error['type'],
                    'message': instruction
                }
                msg = {
                    'action': 'live_suggestion',
                    'data': json.dumps(payload)
                }
                # Use executeJavaScript for absolute reliability across threads
                palette.executeJavaScript(f"window.postMessage({json.dumps(msg)}, '*')")
                
                # Also log to observer history but only occasionally
                if (current_time % 30 < 2): # Log every ~30 seconds of activity
                     log_msg = {'action': 'observer_message', 'message': f"💡 Tip: {top_error['message']}"}
                     palette.executeJavaScript(f"window.postMessage({json.dumps(log_msg)}, '*')")

        else:
            # 7. No Errors - Positive Reinforcement (Real-time basic guidance)
            import time
            current_time = time.time()
            # Only give positive commentary every 20 seconds to avoid annoyance
            if (current_time - last_suggestion_time) > 20:
                comment = instruction_generator.generate_status_update(state)
                if comment:
                    # Send friendly info message
                    payload = {
                        'error_type': 'info', # Info type for blue/green styling
                        'message': f"👀 {comment}"
                    }
                    msg = {
                        'action': 'live_suggestion',
                        'data': json.dumps(payload)
                    }
                    palette.executeJavaScript(f"window.postMessage({json.dumps(msg)}, '*')")
                    
                    last_suggestion_time = current_time
                
    except Exception as e:
        print(f"Error in workspace change callback: {e}")



def create_palette():
    """Create or show the right-side HTML palette."""
    palette = ui.palettes.itemById(PALETTE_ID)
    if palette:
        palette.isVisible = True
        try:
            palette.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateRight
        except:
            # Some Fusion builds can throw InternalValidationError on docking; ignore.
            pass
        return palette

    cmd_dir = os.path.dirname(os.path.realpath(__file__))
    html_path = os.path.join(cmd_dir, PALETTE_HTML_FILE)

    if not os.path.exists(html_path):
        ui.messageBox("HTML file not found:\n{}".format(html_path))
        return None

    html_url = 'file:///' + html_path.replace('\\', '/')

    palette = ui.palettes.add(
        PALETTE_ID,
        "AI Design Assistant",
        html_url,
        True,
        True,
        True,
        320,
        600
    )

    try:
        palette.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateRight
    except:
        pass

    on_html = MyHtmlHandler()
    palette.incomingFromHTML.add(on_html)
    handlers.append(on_html)

    return palette


# -----------------------------------------------------------------------------
# Command wiring (button in Solid → Create panel)
# -----------------------------------------------------------------------------

class ShowPaletteExecuteHandler(adsk.core.CommandEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            create_palette()
        except:
            ui.messageBox("Execute error:\n{}".format(traceback.format_exc()))


class ShowPaletteCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args):
        try:
            cmd = args.command
            onExecute = ShowPaletteExecuteHandler()
            cmd.execute.add(onExecute)
            handlers.append(onExecute)
        except:
            ui.messageBox("Created error:\n{}".format(traceback.format_exc()))


def start():
    try:
        cmd_defs = ui.commandDefinitions
        
        # 1. Clean up old control from SolidCreatePanel if it exists
        ws = ui.workspaces.itemById('FusionSolidEnvironment')
        old_panel = ws.toolbarPanels.itemById('SolidCreatePanel')
        if old_panel:
            old_cntrl = old_panel.controls.itemById('AI_Assistant_ShowPalette')
            if old_cntrl:
                old_cntrl.deleteMe()

        # 2. Clean up existing command definition
        cmd_def = cmd_defs.itemById('AI_Assistant_ShowPalette')
        if cmd_def:
            cmd_def.deleteMe()

        # 3. Create fresh command definition with professional icons
        icon_folder = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'paletteShow', 'resources')
        cmd_def = cmd_defs.addButtonDefinition(
            'AI_Assistant_ShowPalette',
            'AI Assistant',
            'Open the AI Design Assistant chat palette.',
            icon_folder
        )

        onCreated = ShowPaletteCreatedHandler()
        cmd_def.commandCreated.add(onCreated)
        handlers.append(onCreated)

        # 4. Create or get the dedicated AI Assistant panel
        # Target the Solid Tab specifically to place it next to Select
        solid_tab = ws.toolbarTabs.itemById('SolidTab')
        if solid_tab:
            # Check if panel already exists
            panel = solid_tab.toolbarPanels.itemById('AI_Assistant_Panel')
            if not panel:
                # Add after SelectPanel
                panel = solid_tab.toolbarPanels.add('AI_Assistant_Panel', 'AI ASSISTANT', 'SelectPanel', True)
            
            # Add the button to the new panel
            control = panel.controls.addCommand(cmd_def)
            control.isPromoted = True
            control.isPromotedByDefault = True

        # 5. Initialize Learning System
        start_learning_system()

        # 6. Add Observer
        global observer_handler
        observer_handler = MyCommandStartingHandler()
        ui.commandStarting.add(observer_handler)
        handlers.append(observer_handler)

        create_palette()
        
    except:
        ui.messageBox("Critical Error starting AI Assistant:\n{}".format(traceback.format_exc()))



def stop():
    try:
        # 1. Delete Palette
        palette = ui.palettes.itemById(PALETTE_ID)
        if palette:
            palette.deleteMe()

        # 2. Delete Control and Panel
        ws = ui.workspaces.itemById('FusionSolidEnvironment')
        if ws:
            # Cleanup old location just in case
            old_panel = ws.toolbarPanels.itemById('SolidCreatePanel')
            if old_panel:
                old_cntrl = old_panel.controls.itemById('AI_Assistant_ShowPalette')
                if old_cntrl:
                    old_cntrl.deleteMe()

            # Cleanup new location
            solid_tab = ws.toolbarTabs.itemById('SolidTab')
            if solid_tab:
                panel = solid_tab.toolbarPanels.itemById('AI_Assistant_Panel')
                if panel:
                    cntrl = panel.controls.itemById('AI_Assistant_ShowPalette')
                    if cntrl:
                        cntrl.deleteMe()
                    
                    # Delete the panel itself if it's now empty
                    if panel.controls.count == 0:
                        panel.deleteMe()

        # 3. Delete Command Definition
        cmd_def = ui.commandDefinitions.itemById('AI_Assistant_ShowPalette')
        if cmd_def:
            cmd_def.deleteMe()
            
    except:
        pass
