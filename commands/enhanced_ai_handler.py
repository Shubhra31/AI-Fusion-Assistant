# enhanced_ai_handler.py
# Advanced AI handler with natural language understanding and multi-body editing

import adsk.core, adsk.fusion, traceback, json, re
from typing import Dict, List, Any, Optional, Tuple

class EnhancedAIHandler:
    """
    Enhanced AI handler that:
    1. Understands natural language in any format
    2. Analyzes user intent
    3. Builds commands dynamically
    4. Handles multi-body editing with context awareness
    """
    
    def __init__(self):
        self.conversation_history = []
        self.created_bodies = {}  # Track all bodies created by AI with names
        self.last_operation = None
        self.current_context = {}
        
    def analyze_prompt(self, prompt: str, mode: str) -> Dict[str, Any]:
        """
        Analyze user prompt using enhanced AI to understand intent.
        Returns structured command data.
        """
        # Build enhanced system prompt with context awareness
        system_prompt = self._build_enhanced_system_prompt(mode)
        
        # Add conversation history for context
        messages = [{"role": "system", "content": system_prompt}]
        
        # Add recent conversation history (last 5 exchanges)
        for hist in self.conversation_history[-5:]:
            messages.append({"role": "user", "content": hist["user"]})
            messages.append({"role": "assistant", "content": hist["assistant"]})
        
        # Add current bodies context
        context_info = self._build_context_info()
        if context_info:
            messages.append({
                "role": "system", 
                "content": f"Current design context:\n{context_info}"
            })
        
        # Add current prompt
        messages.append({"role": "user", "content": prompt})
        
        return {
            "messages": messages,
            "context": self.current_context,
            "bodies": self.created_bodies
        }
    
    def _build_enhanced_system_prompt(self, mode: str) -> str:
        """Build enhanced system prompt with natural language understanding."""
        
        base_prompt = """You are an advanced AI assistant for Autodesk Fusion 360 CAD software.

CORE CAPABILITIES:
1. Understand natural language in ANY format or sentence structure
2. Analyze user intent even with unclear or ambiguous requests
3. Handle references to specific bodies by name, description, or context
4. Support editing individual bodies in multi-body designs
5. Remember conversation context and previous operations

NATURAL LANGUAGE UNDERSTANDING RULES:
- Accept ANY sentence format: questions, commands, casual speech, technical terms
- Understand pronouns: "it", "that", "the last one", "the first body", etc.
- Recognize body references: "the box", "the cylinder I just made", "body 1", "the red one"
- Interpret vague dimensions: "small", "large", "about 50mm", "roughly the same size"
- Handle multi-step requests: "create a box then add holes and fillet it"
- Understand editing intent: "make it bigger", "change the radius", "move that to the left"

BODY MANAGEMENT:
- Track all bodies created during the session
- Allow editing specific bodies by name, index, or description
- Support operations on multiple bodies: "fillet all boxes", "move the cylinders"
- Maintain body relationships and dependencies

"""
        
        if mode == "Guide":
            base_prompt += """
MODE: Guide
- Provide clear, step-by-step instructions
- Explain WHY each step is needed
- Suggest alternatives when appropriate
- Use simple language for beginners
- Return plain text instructions (no JSON)
"""
        else:  # Agent mode
            base_prompt += """
MODE: Agent
- Automatically execute operations
- Return STRICT JSON format: {"action": string, "parameters": object, "target": object}
- "target" specifies which body/bodies to operate on

TARGET SPECIFICATION:
{
  "type": "last" | "all" | "named" | "indexed" | "filtered",
  "value": string | number | array,
  "description": string (optional, for clarity)
}

Examples:
- {"type": "last"} - Last created/modified body
- {"type": "named", "value": "Box1"} - Body named "Box1"
- {"type": "indexed", "value": 0} - First body (0-indexed)
- {"type": "filtered", "value": ["Box1", "Cylinder1"]} - Multiple specific bodies
- {"type": "all"} - All bodies in design

ENHANCED ACTIONS (in addition to existing commands):
1) edit_body_dimension
   parameters: {"dimension_type": "length"|"width"|"height"|"diameter"|"radius", "new_value_mm": float}
   target: which body to edit
   
2) rename_body
   parameters: {"new_name": string}
   target: which body to rename
   
3) select_body_by_description
   parameters: {"description": string}
   Returns: body reference for subsequent operations
   
4) modify_body_position
   parameters: {"position_type": "absolute"|"relative", "x_mm": float, "y_mm": float, "z_mm": float}
   target: which body to move
   
5) apply_material
   parameters: {"material_name": string}
   target: which body/bodies
   
6) change_appearance
   parameters: {"color": string, "opacity": float}
   target: which body/bodies
   
7) copy_body
   parameters: {"count": int, "offset_x": float, "offset_y": float, "offset_z": float}
   target: which body to copy
   
8) delete_body
   parameters: {}
   target: which body/bodies to delete
   
9) multi_step_operation
   parameters: {"steps": [{"action": string, "parameters": object, "target": object}]}
   For complex multi-step requests

INTENT ANALYSIS:
When user says:
- "make it bigger/smaller" → edit_body_dimension with relative change
- "change the color to red" → change_appearance
- "move that over there" → modify_body_position
- "delete the box" → delete_body with named target
- "copy this 5 times" → copy_body
- "make all of them steel" → apply_material with target="all"
- "the first one needs to be 100mm" → edit_body_dimension with indexed target

AMBIGUITY HANDLING:
If the request is unclear, return:
{"clarification_needed": true, "question": "specific question to ask user", "suggestions": [possible interpretations]}

RESPONSE FORMAT (Agent mode):
Always return valid JSON. Never include markdown, backticks, or explanatory text outside the JSON.
"""
        
        # Add all existing actions documentation
        base_prompt += self._get_all_actions_documentation()
        
        return base_prompt
    
    def _get_all_actions_documentation(self) -> str:
        """Get documentation for all available actions."""
        return """

AVAILABLE ACTIONS (Complete List):

BASIC SHAPES:
- create_box: {length_mm, width_mm, height_mm}
- create_cylinder: {diameter_mm, height_mm}
- create_sphere: {radius_mm}
- create_cone: {base_diameter_mm, top_diameter_mm, height_mm}
- create_torus: {major_radius_mm, minor_radius_mm}
- create_pyramid: {base_size_mm, height_mm, sides}
- create_pipe: {outer_diameter_mm, inner_diameter_mm, height_mm}

STACKING:
- create_box_on_top_of_last_body: {length_mm, width_mm, height_mm}
- create_cylinder_on_top_of_last_body: {diameter_mm, height_mm}

PLATES:
- create_plate_with_holes: {length_mm, width_mm, thickness_mm, hole_diameter_mm}
- create_square_with_center_hole: {side_mm, thickness_mm, hole_diameter_mm}
- create_square_with_four_holes_offset: {side_mm, thickness_mm, hole_diameter_mm, hole_offset_mm}

HOLES:
- drill_hole_bodies_center: {diameter_mm, scope}
- create_hole_simple: {diameter_mm, depth_mm, scope}
- create_counterbore_hole: {diameter_mm, depth_mm, cbore_diameter_mm, cbore_depth_mm, scope}
- create_countersink_hole: {diameter_mm, depth_mm, csink_diameter_mm, csink_angle_deg, scope}
- create_clearance_hole: {screw_size, fit_type, depth_mm, scope}

MODIFICATIONS:
- add_fillet_bodies: {radius_mm, scope}
- add_chamfer_bodies: {distance_mm, scope}
- shell_bodies: {thickness_mm, scope}
- extrude_box_op: {length_mm, width_mm, height_mm, operation}
- move_bodies_translate: {dx_mm, dy_mm, dz_mm, scope}
- combine_bodies: {operation, target_scope}
- mirror_bodies: {plane, scope}
- offset_top_face: {distance_mm, scope}

PATTERNS:
- circular_pattern: {count, angle_deg, axis}
- rectangular_pattern: {count_x, count_y, spacing_x_mm, spacing_y_mm}

MEASUREMENTS:
- measure_bounding_box: {scope}
- measure_volume: {scope}
- measure_mass: {scope}
- measure_surface_area: {scope}
- measure_center_of_mass: {scope}
- measure_moment_of_inertia: {scope}

UTILITIES:
- undo_last_ai_action: {}
"""
    
    def _build_context_info(self) -> str:
        """Build context information about current design state."""
        if not self.created_bodies:
            return ""
        
        info_lines = ["Bodies in current design:"]
        for idx, (name, body_info) in enumerate(self.created_bodies.items()):
            info_lines.append(f"{idx+1}. {name}: {body_info.get('type', 'unknown')} - {body_info.get('description', '')}")
        
        if self.last_operation:
            info_lines.append(f"\nLast operation: {self.last_operation}")
        
        return "\n".join(info_lines)
    
    def track_body(self, body, body_type: str, description: str = ""):
        """Track a newly created or modified body."""
        if body and hasattr(body, 'name'):
            self.created_bodies[body.name] = {
                'type': body_type,
                'description': description,
                'body_ref': body,
                'created_at': len(self.conversation_history)
            }
    
    def get_body_by_target(self, target: Dict[str, Any], root) -> List:
        """
        Get body/bodies based on target specification.
        Returns list of bodies matching the target.
        """
        target_type = target.get('type', 'last')
        
        if target_type == 'all':
            return self._get_all_bodies(root)
        
        elif target_type == 'last':
            if self.created_bodies:
                last_name = list(self.created_bodies.keys())[-1]
                body_info = self.created_bodies[last_name]
                return [body_info['body_ref']]
            return []
        
        elif target_type == 'named':
            name = target.get('value')
            if name in self.created_bodies:
                return [self.created_bodies[name]['body_ref']]
            # Try to find by partial name match
            for body_name, body_info in self.created_bodies.items():
                if name.lower() in body_name.lower():
                    return [body_info['body_ref']]
            return []
        
        elif target_type == 'indexed':
            index = target.get('value', 0)
            all_bodies = self._get_all_bodies(root)
            if 0 <= index < len(all_bodies):
                return [all_bodies[index]]
            return []
        
        elif target_type == 'filtered':
            names = target.get('value', [])
            bodies = []
            for name in names:
                if name in self.created_bodies:
                    bodies.append(self.created_bodies[name]['body_ref'])
            return bodies
        
        return []
    
    def _get_all_bodies(self, root) -> List:
        """Get all bodies in the design."""
        bodies = []
        for i in range(root.bRepBodies.count):
            bodies.append(root.bRepBodies.item(i))
        return bodies
    
    def add_to_history(self, user_prompt: str, ai_response: str):
        """Add exchange to conversation history."""
        self.conversation_history.append({
            'user': user_prompt,
            'assistant': ai_response
        })
    
    def parse_natural_language_dimension(self, text: str) -> Optional[float]:
        """
        Parse dimension from natural language.
        Examples: "50mm", "5cm", "about 50", "roughly 100mm"
        """
        # Remove qualifiers
        text = text.lower().replace('about', '').replace('roughly', '').replace('approximately', '').strip()
        
        # Extract number and unit
        match = re.search(r'([\d.]+)\s*(mm|cm|m|inch|in)?', text)
        if match:
            value = float(match.group(1))
            unit = match.group(2) or 'mm'
            
            # Convert to mm
            if unit == 'cm':
                value *= 10
            elif unit == 'm':
                value *= 1000
            elif unit in ['inch', 'in']:
                value *= 25.4
            
            return value
        
        return None
    
    def interpret_relative_change(self, current_value: float, change_description: str) -> float:
        """
        Interpret relative changes like "bigger", "smaller", "double", "half"
        """
        desc = change_description.lower()
        
        if 'double' in desc or 'twice' in desc:
            return current_value * 2
        elif 'half' in desc or 'halve' in desc:
            return current_value / 2
        elif 'triple' in desc:
            return current_value * 3
        elif 'bigger' in desc or 'larger' in desc or 'increase' in desc:
            # Default 20% increase
            return current_value * 1.2
        elif 'smaller' in desc or 'reduce' in desc or 'decrease' in desc:
            # Default 20% decrease
            return current_value * 0.8
        
        return current_value


class BodySelector:
    """Helper class for intelligent body selection."""
    
    @staticmethod
    def find_by_description(description: str, all_bodies: List, created_bodies: Dict) -> List:
        """
        Find bodies matching a natural language description.
        Examples: "the box", "all cylinders", "the red one", "the biggest one"
        """
        desc_lower = description.lower()
        matches = []
        
        # Check for type-based selection
        if 'box' in desc_lower or 'cube' in desc_lower or 'rectangle' in desc_lower:
            for name, info in created_bodies.items():
                if info['type'] in ['box', 'cube', 'rectangle']:
                    matches.append(info['body_ref'])
        
        elif 'cylinder' in desc_lower or 'tube' in desc_lower or 'pipe' in desc_lower:
            for name, info in created_bodies.items():
                if info['type'] in ['cylinder', 'pipe', 'tube']:
                    matches.append(info['body_ref'])
        
        elif 'sphere' in desc_lower or 'ball' in desc_lower:
            for name, info in created_bodies.items():
                if info['type'] in ['sphere', 'ball']:
                    matches.append(info['body_ref'])
        
        # Check for size-based selection
        elif 'biggest' in desc_lower or 'largest' in desc_lower:
            if all_bodies:
                largest = max(all_bodies, key=lambda b: b.volume)
                matches.append(largest)
        
        elif 'smallest' in desc_lower or 'tiniest' in desc_lower:
            if all_bodies:
                smallest = min(all_bodies, key=lambda b: b.volume)
                matches.append(smallest)
        
        # Check for position-based selection
        elif 'first' in desc_lower:
            if all_bodies:
                matches.append(all_bodies[0])
        
        elif 'last' in desc_lower or 'latest' in desc_lower or 'recent' in desc_lower:
            if all_bodies:
                matches.append(all_bodies[-1])
        
        # Check for "all" references
        elif 'all' in desc_lower or 'every' in desc_lower or 'everything' in desc_lower:
            matches = all_bodies
        
        return matches if matches else all_bodies[-1:] if all_bodies else []


# Global instance
_enhanced_handler = None

def get_enhanced_handler() -> EnhancedAIHandler:
    """Get or create the global enhanced handler instance."""
    global _enhanced_handler
    if _enhanced_handler is None:
        _enhanced_handler = EnhancedAIHandler()
    return _enhanced_handler
