# enhanced_guide_system.py
# Enhanced Guide mode with detailed educational responses
DESCRIPTION = "Enhanced Guide mode for educational step-by-step instructions"

import adsk.core, adsk.fusion

class EnhancedGuideSystem:
    """
    Enhanced Guide mode that provides detailed, educational responses
    with clear explanations for engineering students.
    """
    
    def __init__(self):
        self.knowledge_base = self._build_knowledge_base()
    
    def _build_knowledge_base(self):
        """Build comprehensive knowledge base for educational responses"""
        return {
            # Car Chassis Design
            'car_chassis': {
                'keywords': ['chassis', 'frame', 'car', 'vehicle', 'tubular'],
                'guide': """
**CREATING A CAR CHASSIS - STEP BY STEP**

**UNDERSTANDING THE DESIGN:**
A car chassis is the structural backbone that supports all vehicle components.
We'll create a tubular space frame - the most common type for race cars and student projects.

**WHY TUBULAR DESIGN?**
- Lightweight yet strong
- Easy to fabricate (welding tubes)
- Excellent strength-to-weight ratio
- Allows for custom shapes

**STEP 1: PLAN YOUR DIMENSIONS**
Typical small race car chassis:
- Length: 2000mm (2 meters) - provides wheelbase
- Width: 800mm (80 cm) - accommodates driver
- Height: 400mm (40 cm) - ground clearance + roll protection
- Tube: 40mm diameter, 3mm wall thickness

**STEP 2: CREATE MAIN SIDE RAILS**
1. Start with XY plane sketch
2. Draw two concentric circles:
   • Outer: 40mm diameter (tube OD)
   • Inner: 34mm diameter (40 - 2×3mm wall)
3. Extrude 2000mm along X-axis
4. This creates one hollow side rail
5. Copy and offset by 760mm in Y direction for second rail

**WHY HOLLOW?** Saves 70% weight while keeping 90% strength!

**STEP 3: ADD CROSS MEMBERS**
1. Create YZ plane sketch
2. Same hollow tube profile (40mm OD, 34mm ID)
3. Extrude 800mm across width
4. Position at these locations:
   • 400mm from front (20% of length)
   • 800mm from front (40%)
   • 1200mm from front (60%)
   • 1600mm from front (80%)

**WHY 4 CROSS MEMBERS?**
- Distributes loads evenly
- Prevents twisting (torsional rigidity)
- Provides mounting points for components

**STEP 4: ADD VERTICAL POSTS**
1. Create hollow tube profiles at corners
2. Extrude 400mm upward (Z direction)
3. Place at four corners:
   • Front-left, front-right
   • Rear-left, rear-right

**PURPOSE:**
- Roll-over protection (safety!)
- Mounting for body panels
- Creates 3D structure (not just flat frame)

**STEP 5: ADD DIAGONAL BRACING (OPTIONAL)**
1. Connect lower-front to upper-rear
2. Connect lower-rear to upper-front
3. Creates X-pattern when viewed from side

**WHY DIAGONALS?**
- Prevents frame from flexing
- Triangulation = strongest structure
- Minimal weight addition, huge strength gain

**STEP 6: MATERIAL SELECTION**
For students, use **Steel AISI 4130 (Chromoly)**:
- Strong and weldable
- Affordable
- Standard for race cars
- Density: 7.85 g/cm³

**STEP 7: CALCULATE WEIGHT**
Use Fusion's "Measure Mass" feature:
- Typical chassis: 30-50 kg
- If over 60kg, consider thinner tubes
- If under 25kg, check strength

**STEP 8: ADD MOUNTING POINTS**
Create small plates with holes at:
- Suspension pickup points (4 corners)
- Engine mounts (center)
- Seat mounts (driver position)
- Steering column mount

**STEP 9: VALIDATION**
Check these:
✓ All tubes connected at joints
✓ Symmetric left-right
✓ No tubes longer than 1m unsupported
✓ All joints have gussets or reinforcement

**STEP 10: DOCUMENTATION**
Create:
1. Bill of Materials (BOM) - list all tubes
2. Assembly drawing - how it fits together
3. Welding diagram - where to weld
4. Design calculations - prove it's strong enough

**NEXT STEPS:**
- Run FEA simulation (Fusion Simulation workspace)
- Add suspension mounting details
- Design body panels
- Plan manufacturing sequence

**SAFETY NOTE:** Always include roll cage for driver protection!
                """,
                'agent_command': 'create_car_chassis'
            },
            
            # Mounting Bracket
            'bracket': {
                'keywords': ['bracket', 'mount', 'L-bracket', 'angle', 'support'],
                'guide': """
**DESIGNING A MOUNTING BRACKET - ENGINEERING GUIDE**

**WHAT IS A BRACKET?**
A bracket is a structural component that:
- Connects two parts at an angle
- Transfers loads between components
- Provides adjustable mounting
- Allows assembly/disassembly

**TYPES OF BRACKETS:**
1. **L-Bracket** - 90° angle (most common)
2. **T-Bracket** - Three-way connection
3. **Flat Bracket** - Simple plate with holes
4. **Gusset** - Triangular reinforcement

**DESIGN PRINCIPLES:**

**1. LOAD PATH ANALYSIS**
Ask yourself:
- Where does the force come from?
- Where does it go?
- Is it tension, compression, or bending?

**Rule:** Design to carry loads in tension/compression, NOT bending!

**2. MATERIAL THICKNESS**
General guidelines:
- Light duty (< 100N): 3mm steel
- Medium duty (100-500N): 5mm steel
- Heavy duty (> 500N): 8-10mm steel

**Formula:** Thickness ≈ √(Force / Material_Strength) × Safety_Factor

**3. FILLET RADIUS**
CRITICAL: Inside corners MUST have fillets!

**Why?**
- Sharp corners = stress concentrations
- Stress can be 3-10× higher at sharp corners
- Leads to crack initiation and failure

**Recommended fillet radius:**
- Minimum: 2× material thickness
- Typical: 5-15mm
- Heavy loads: 20mm+

**4. HOLE PLACEMENT**
Rules for bolt holes:
- Distance from edge ≥ 2× hole diameter
- Distance between holes ≥ 3× hole diameter
- Use standard clearance holes (M6, M8, M10)

**Example:** M8 bolt (8mm)
- Hole diameter: 9mm (clearance)
- Edge distance: ≥ 18mm
- Hole spacing: ≥ 27mm

**STEP-BY-STEP CREATION:**

**STEP 1: CREATE BASE PLATE**
1. Sketch rectangle on XY plane
   • Example: 100mm × 50mm
2. Extrude upward 5mm
3. This is your mounting surface

**STEP 2: CREATE VERTICAL PLATE**
1. Sketch on XZ plane
   • Example: 100mm × 80mm
   • Start at Z = 5mm (top of base)
2. Extrude 5mm in Y direction
3. Creates the vertical mounting surface

**STEP 3: JOIN THE PLATES**
1. Use "Combine" → "Join" operation
2. Creates single solid body
3. Now it's one piece, not two

**STEP 4: ADD FILLET (CRITICAL!)**
1. Select the inside corner edge
2. Apply fillet: 10mm radius
3. This strengthens the joint significantly

**Before fillet:** Stress concentration factor = 8×
**After fillet:** Stress concentration factor = 2×
**Result:** 4× stronger joint!

**STEP 5: ADD MOUNTING HOLES**
Base plate holes (2):
- Position: 20mm from each end
- Centered on width
- M6 or M8 clearance holes

Vertical plate holes (2):
- Position: 20mm from top and bottom
- Centered on width
- Same size as base holes

**STEP 6: ADD CHAMFERS**
1. Select all outside edges
2. Apply 1-2mm chamfer
3. Removes sharp edges (safety)
4. Easier to handle and assemble

**STEP 7: MATERIAL SELECTION**
Common materials:
- **Steel 1020**: Cheap, easy to machine
- **Aluminum 6061**: Lightweight, corrosion resistant
- **Stainless 304**: Corrosion resistant, expensive

**STEP 8: CALCULATE STRENGTH**
Simple bending formula:
Stress = (Force × Distance) / Section_Modulus

**Example:**
- Force: 500N at end of 80mm vertical
- Moment: 500N × 80mm = 40,000 N·mm
- Section modulus: (5mm × 100mm²) / 6 ≈ 833 mm³
- Stress: 40,000 / 833 ≈ 48 MPa

**Is this safe?**
- Steel yield strength: 250 MPa
- Safety factor: 250 / 48 ≈ 5.2
- ✓ SAFE! (Safety factor > 2 is good)

**ADVANCED TECHNIQUES:**

**1. ADD GUSSET**
- Triangular plate connecting base to vertical
- Increases strength 3-5×
- Minimal weight addition
- Essential for heavy loads

**2. RIB REINFORCEMENT**
- Vertical ribs on back of vertical plate
- Prevents plate from bending
- Common in cast brackets

**3. LIGHTENING HOLES**
- Remove material where not needed
- Reduces weight 20-40%
- Maintains strength if done correctly

**COMMON MISTAKES:**
❌ Sharp inside corners → Stress concentrations
❌ Holes too close to edge → Tearing
❌ Too thin material → Bending/failure
❌ No safety factor → Unexpected failure
❌ Wrong bolt size → Loosening or breaking

**BEST PRACTICES:**
✓ Always use fillets on inside corners
✓ Follow hole spacing rules
✓ Include safety factor of 2-3
✓ Choose appropriate material
✓ Consider manufacturing method
✓ Test with FEA if critical application

**MANUFACTURING NOTES:**
- Can be cut from plate (laser/waterjet)
- Can be bent from single sheet (if no fillet)
- Can be welded from two pieces
- Can be cast (for complex shapes)

**NEXT STEPS:**
1. Run FEA to verify strength
2. Create manufacturing drawing
3. Specify tolerances
4. Choose fasteners
5. Plan assembly sequence
                """,
                'agent_command': 'create_mounting_bracket'
            },
            
            # Gear Design
            'gear': {
                'keywords': ['gear', 'spur', 'teeth', 'cog', 'transmission'],
                'guide': """
**SPUR GEAR DESIGN - COMPLETE ENGINEERING GUIDE**

**WHAT ARE GEARS?**
Gears transmit rotational motion and torque between shafts.

**WHY USE GEARS?**
- Change speed (speed up or slow down)
- Change direction of rotation
- Increase or decrease torque
- Precise motion control

**GEAR TERMINOLOGY:**

**1. NUMBER OF TEETH (N)**
- Total count of teeth on gear
- More teeth = larger gear = slower rotation
- Typical range: 12-100 teeth

**2. MODULE (m)**
- Size of the teeth (in mm)
- Larger module = bigger, stronger teeth
- Standard modules: 1, 1.5, 2, 2.5, 3, 4, 5 mm
- **Rule:** Use same module for mating gears!

**3. PITCH DIAMETER (PD)**
- Diameter where teeth mesh
- **Formula:** PD = m × N
- Example: m=2, N=20 → PD = 40mm

**4. OUTER DIAMETER (OD)**
- Outside diameter of gear
- **Formula:** OD = PD + 2m
- Example: PD=40, m=2 → OD = 44mm

**5. ROOT DIAMETER (RD)**
- Diameter at base of teeth
- **Formula:** RD = PD - 2.5m
- Example: PD=40, m=2 → RD = 35mm

**6. PRESSURE ANGLE (α)**
- Angle of tooth profile
- Standard: 20° (most common)
- Alternative: 14.5° (older), 25° (heavy duty)

**7. FACE WIDTH (FW)**
- Thickness of gear
- **Rule of thumb:** FW = 8m to 12m
- Example: m=2 → FW = 16-24mm

**GEAR RATIO CALCULATION:**

**Speed Ratio = N₂ / N₁**
- N₁ = driving gear teeth
- N₂ = driven gear teeth

**Examples:**
- 20 teeth driving 40 teeth → Ratio = 2:1 (half speed, double torque)
- 40 teeth driving 20 teeth → Ratio = 0.5:1 (double speed, half torque)

**DESIGN PROCESS:**

**STEP 1: DETERMINE REQUIREMENTS**
Ask:
1. What speed ratio do I need?
2. How much torque must it transmit?
3. How much space do I have?
4. What speed will it run at?

**STEP 2: SELECT MODULE**
Guidelines:
- Low power (< 100W): m = 1-2mm
- Medium power (100-1000W): m = 2-4mm
- High power (> 1000W): m = 4-8mm

**STEP 3: CALCULATE NUMBER OF TEETH**
**For speed ratio R:**
- Choose N₁ (driving gear)
- Calculate N₂ = N₁ × R

**Example:** Need 3:1 reduction
- Choose N₁ = 20 teeth
- N₂ = 20 × 3 = 60 teeth

**STEP 4: CALCULATE DIMENSIONS**
Using m=2, N=20:
- PD = 2 × 20 = 40mm
- OD = 40 + 2(2) = 44mm
- RD = 40 - 2.5(2) = 35mm
- FW = 10(2) = 20mm

**STEP 5: CALCULATE CENTER DISTANCE**
**Center Distance = (PD₁ + PD₂) / 2**

Example:
- Gear 1: PD = 40mm
- Gear 2: PD = 120mm
- Center = (40 + 120) / 2 = 80mm

**STEP 6: CREATE IN CAD**

**Simplified Method (for visualization):**
1. Draw outer circle (OD)
2. Draw root circle (RD)
3. Draw bore hole (shaft diameter)
4. Extrude to face width

**Accurate Method (for manufacturing):**
1. Use gear generator tool
2. Specify: module, teeth, pressure angle
3. Generates true involute tooth profile
4. Add bore and keyway

**STEP 7: ADD FEATURES**

**Bore (Shaft Hole):**
- Diameter = shaft diameter + clearance
- Typical: 6mm, 8mm, 10mm, 12mm

**Keyway:**
- Prevents gear from spinning on shaft
- Standard sizes for each shaft diameter
- Example: 8mm shaft → 2mm × 2mm keyway

**Hub (Optional):**
- Extended center section
- Provides more support
- Typical: 1.5× bore diameter

**Set Screw Holes:**
- Alternative to keyway
- M3 or M4 tapped holes
- 2-3 holes at 120° spacing

**MATERIAL SELECTION:**

**1. Plastic (Nylon, Delrin)**
- Pros: Quiet, self-lubricating, cheap
- Cons: Lower strength, wear faster
- Use: Low load, low speed

**2. Brass**
- Pros: Easy to machine, corrosion resistant
- Cons: Softer than steel
- Use: Light loads, decorative

**3. Steel (1045)**
- Pros: Strong, durable, affordable
- Cons: Needs lubrication, can rust
- Use: Most applications

**4. Hardened Steel**
- Pros: Very strong, wear resistant
- Cons: Expensive, hard to machine
- Use: High load, high speed

**STRENGTH CALCULATION:**

**Lewis Formula (simplified):**
Stress = (Torque × K) / (m × FW × N)

Where K is a constant ≈ 6 for steel

**Example:**
- Torque: 10 N·m = 10,000 N·mm
- m = 2mm, FW = 20mm, N = 20
- Stress = (10,000 × 6) / (2 × 20 × 20)
- Stress = 75 MPa

**Is this safe?**
- Steel yield: 250 MPa
- Safety factor: 250 / 75 ≈ 3.3
- ✓ SAFE!

**COMMON PROBLEMS:**

**1. BACKLASH**
- Gap between mating teeth
- Causes: Wear, manufacturing tolerances
- Solution: Adjust center distance, use anti-backlash gears

**2. NOISE**
- Causes: Misalignment, poor tooth profile, no lubrication
- Solution: Precision manufacturing, proper alignment, lubricate

**3. WEAR**
- Causes: High loads, poor lubrication, contamination
- Solution: Harder materials, better lubrication, seals

**4. TOOTH BREAKAGE**
- Causes: Overload, stress concentrations, fatigue
- Solution: Larger module, better material, reduce load

**MANUFACTURING METHODS:**

**1. Hobbing** (Best for production)
- Uses rotating cutter
- Very accurate
- Fast for large quantities

**2. Milling** (Good for prototypes)
- Uses gear cutter
- Slower but versatile
- Good for small quantities

**3. 3D Printing** (Prototyping only)
- Fast and cheap
- Lower strength
- Good for testing fit

**4. Laser Cutting** (2D gears only)
- Fast for flat gears
- No tooth profile accuracy
- Decorative or low-load only

**ASSEMBLY TIPS:**
1. Ensure shafts are parallel
2. Set correct center distance
3. Check for smooth rotation by hand
4. Apply appropriate lubricant
5. Check for excessive noise or vibration

**NEXT STEPS:**
1. Create gear train layout
2. Calculate all gear ratios
3. Design shafts and bearings
4. Plan lubrication system
5. Create assembly drawing
                """,
                'agent_command': 'create_spur_gear'
            }
        }
    
    def get_enhanced_guide(self, user_query):
        """Get enhanced educational guide based on user query"""
        query_lower = user_query.lower()
        
        # Check each knowledge base entry
        for topic, data in self.knowledge_base.items():
            for keyword in data['keywords']:
                if keyword in query_lower:
                    return {
                        'guide_text': data['guide'],
                        'agent_command': data.get('agent_command'),
                        'topic': topic
                    }
        
        # Default response if no match
        return None


# Global instance
_enhanced_guide = None

def get_enhanced_guide_system():
    """Get or create the global enhanced guide system"""
    global _enhanced_guide
    if _enhanced_guide is None:
        _enhanced_guide = EnhancedGuideSystem()
    return _enhanced_guide
