# body_editing_features.py
# Advanced body editing capabilities for multi-body designs

import adsk.core, adsk.fusion, traceback
from typing import List, Dict, Any, Optional

def edit_body_dimension(body, dimension_type: str, new_value_mm: float, root) -> bool:
    """
    Edit a specific dimension of a body.
    Works by finding the original feature and modifying its parameters.
    """
    try:
        # Get the creating feature
        creating_feature = None
        
        # Check extrude features
        for i in range(root.features.extrudeFeatures.count):
            feat = root.features.extrudeFeatures.item(i)
            for j in range(feat.bodies.count):
                if feat.bodies.item(j) == body:
                    creating_feature = feat
                    break
            if creating_feature:
                break
        
        if not creating_feature:
            return False
        
        # Get the profile sketch
        profile = creating_feature.profile
        if not profile or not profile.parentSketch:
            return False
        
        sketch = profile.parentSketch
        
        # Modify sketch dimensions based on type
        if dimension_type in ['length', 'width']:
            # Find rectangle dimensions
            for i in range(sketch.sketchDimensions.count):
                dim = sketch.sketchDimensions.item(i)
                if dimension_type == 'length' and i == 0:  # First dimension
                    dim.parameter.value = new_value_mm / 10.0  # Convert mm to cm
                    return True
                elif dimension_type == 'width' and i == 1:  # Second dimension
                    dim.parameter.value = new_value_mm / 10.0
                    return True
        
        elif dimension_type in ['height', 'depth']:
            # Modify extrude distance
            if hasattr(creating_feature, 'extentOne'):
                extent = creating_feature.extentOne
                if extent.extentType == adsk.fusion.FeatureExtentTypes.DistanceExtentType:
                    extent.distance.value = new_value_mm / 10.0  # Convert mm to cm
                    return True
        
        elif dimension_type in ['diameter', 'radius']:
            # Find circle dimension
            for i in range(sketch.sketchDimensions.count):
                dim = sketch.sketchDimensions.item(i)
                if dimension_type == 'diameter':
                    dim.parameter.value = new_value_mm / 10.0
                elif dimension_type == 'radius':
                    dim.parameter.value = (new_value_mm * 2) / 10.0  # Convert radius to diameter
                return True
        
        return False
        
    except:
        return False


def rename_body(body, new_name: str) -> bool:
    """Rename a body."""
    try:
        body.name = new_name
        return True
    except:
        return False


def modify_body_position(body, position_type: str, x_mm: float, y_mm: float, z_mm: float, root) -> bool:
    """
    Modify body position.
    position_type: 'absolute' or 'relative'
    """
    try:
        move_feats = root.features.moveFeatures
        col = adsk.core.ObjectCollection.create()
        col.add(body)
        
        if position_type == 'relative':
            # Relative movement
            vec = adsk.core.Vector3D.create(x_mm / 10.0, y_mm / 10.0, z_mm / 10.0)
            mx = adsk.core.Matrix3D.create()
            mx.translation = vec
        else:
            # Absolute positioning
            bb = body.boundingBox
            current_x = (bb.minPoint.x + bb.maxPoint.x) / 2.0
            current_y = (bb.minPoint.y + bb.maxPoint.y) / 2.0
            current_z = (bb.minPoint.z + bb.maxPoint.z) / 2.0
            
            dx = (x_mm / 10.0) - current_x
            dy = (y_mm / 10.0) - current_y
            dz = (z_mm / 10.0) - current_z
            
            vec = adsk.core.Vector3D.create(dx, dy, dz)
            mx = adsk.core.Matrix3D.create()
            mx.translation = vec
        
        move_input = move_feats.createInput(col, mx)
        move_feats.add(move_input)
        return True
        
    except:
        return False


def apply_material_to_body(body, material_name: str, design) -> bool:
    """Apply material to a specific body."""
    try:
        # Get material library
        materials = design.materials
        
        # Find material by name (case-insensitive partial match)
        target_material = None
        material_name_lower = material_name.lower()
        
        for i in range(materials.count):
            mat = materials.item(i)
            if material_name_lower in mat.name.lower():
                target_material = mat
                break
        
        if not target_material:
            # Try common materials
            common_materials = {
                'steel': 'Steel, Stainless',
                'aluminum': 'Aluminum 6061',
                'brass': 'Brass',
                'copper': 'Copper',
                'plastic': 'ABS Plastic',
                'wood': 'Wood',
                'glass': 'Glass'
            }
            
            for key, full_name in common_materials.items():
                if key in material_name_lower:
                    for i in range(materials.count):
                        mat = materials.item(i)
                        if full_name.lower() in mat.name.lower():
                            target_material = mat
                            break
                    break
        
        if target_material:
            body.material = target_material
            return True
        
        return False
        
    except:
        return False


def change_body_appearance(body, color: str = None, opacity: float = 1.0, design = None) -> bool:
    """Change body appearance (color and opacity)."""
    try:
        if not design:
            return False
        
        # Get or create appearance
        app = design.appearances
        
        # Parse color
        color_rgb = _parse_color(color) if color else None
        
        if color_rgb:
            # Create custom appearance
            appearance_name = f"Custom_{color}"
            
            # Check if appearance already exists
            custom_app = None
            for i in range(app.count):
                a = app.item(i)
                if a.name == appearance_name:
                    custom_app = a
                    break
            
            if not custom_app:
                # Create new appearance
                custom_app = app.addByCopy(app.item(0), appearance_name)
            
            # Set color
            color_prop = adsk.core.ColorProperty.cast(custom_app.appearanceProperties.itemById('Color'))
            if color_prop:
                color_prop.value = adsk.core.Color.create(
                    color_rgb[0], color_rgb[1], color_rgb[2], int(opacity * 255)
                )
            
            # Apply to body
            body.appearance = custom_app
            
        # Set opacity
        if body.appearance:
            opacity_prop = adsk.core.FloatProperty.cast(body.appearance.appearanceProperties.itemById('Opacity'))
            if opacity_prop:
                opacity_prop.value = opacity
        
        return True
        
    except:
        return False


def _parse_color(color_name: str) -> Optional[tuple]:
    """Parse color name to RGB values."""
    colors = {
        'red': (255, 0, 0),
        'green': (0, 255, 0),
        'blue': (0, 0, 255),
        'yellow': (255, 255, 0),
        'cyan': (0, 255, 255),
        'magenta': (255, 0, 255),
        'white': (255, 255, 255),
        'black': (0, 0, 0),
        'gray': (128, 128, 128),
        'grey': (128, 128, 128),
        'orange': (255, 165, 0),
        'purple': (128, 0, 128),
        'pink': (255, 192, 203),
        'brown': (165, 42, 42),
        'silver': (192, 192, 192),
        'gold': (255, 215, 0)
    }
    
    return colors.get(color_name.lower())


def copy_body_with_offset(body, count: int, offset_x: float, offset_y: float, offset_z: float, root) -> List:
    """
    Copy a body multiple times with offset.
    Returns list of created bodies.
    """
    try:
        created_bodies = []
        move_feats = root.features.moveFeatures
        
        for i in range(1, count + 1):
            # Create copy by moving
            col = adsk.core.ObjectCollection.create()
            col.add(body)
            
            vec = adsk.core.Vector3D.create(
                (offset_x * i) / 10.0,
                (offset_y * i) / 10.0,
                (offset_z * i) / 10.0
            )
            mx = adsk.core.Matrix3D.create()
            mx.translation = vec
            
            move_input = move_feats.createInput(col, mx)
            move_input.isCopy = True
            move_feat = move_feats.add(move_input)
            
            # Get the copied body
            if move_feat.bodies.count > 0:
                created_bodies.append(move_feat.bodies.item(0))
        
        return created_bodies
        
    except:
        return []


def delete_bodies(bodies: List) -> bool:
    """Delete specified bodies."""
    try:
        for body in bodies:
            body.deleteMe()
        return True
    except:
        return False


def get_body_info(body) -> Dict[str, Any]:
    """Get detailed information about a body."""
    try:
        bb = body.boundingBox
        
        info = {
            'name': body.name,
            'volume_mm3': body.volume * 1000,  # Convert cm³ to mm³
            'bounding_box': {
                'length_mm': (bb.maxPoint.x - bb.minPoint.x) * 10,
                'width_mm': (bb.maxPoint.y - bb.minPoint.y) * 10,
                'height_mm': (bb.maxPoint.z - bb.minPoint.z) * 10
            },
            'face_count': body.faces.count,
            'edge_count': body.edges.count,
            'material': body.material.name if body.material else 'None'
        }
        
        # Get physical properties if material assigned
        if body.material:
            props = body.getPhysicalProperties(adsk.fusion.CalculationAccuracy.MediumCalculationAccuracy)
            info['mass_g'] = props.mass * 1000
            info['center_of_mass'] = {
                'x_mm': props.centerOfMass.x * 10,
                'y_mm': props.centerOfMass.y * 10,
                'z_mm': props.centerOfMass.z * 10
            }
        
        return info
        
    except:
        return {'name': body.name if hasattr(body, 'name') else 'Unknown', 'error': 'Could not get info'}


def list_all_bodies(root) -> List[Dict[str, Any]]:
    """List all bodies in the design with their information."""
    bodies_info = []
    
    for i in range(root.bRepBodies.count):
        body = root.bRepBodies.item(i)
        info = get_body_info(body)
        info['index'] = i
        bodies_info.append(info)
    
    return bodies_info


def cleanup_deleted_body_references(body_name: str, body_tracking_dict: dict = None):
    """
    Clean up all references to a deleted body.
    Call this after deleting a body to remove it from tracking dictionaries.
    
    Args:
        body_name: Name of the deleted body
        body_tracking_dict: Optional dictionary tracking body info (from enhanced_ai_handler)
    """
    try:
        # Remove from body tracking if provided
        if body_tracking_dict and body_name in body_tracking_dict:
            del body_tracking_dict[body_name]
            
        return True
    except:
        return False


# Export functions for use in main command file
__all__ = [
    'edit_body_dimension',
    'rename_body',
    'modify_body_position',
    'apply_material_to_body',
    'change_body_appearance',
    'copy_body_with_offset',
    'delete_bodies',
    'get_body_info',
    'list_all_bodies',
    'cleanup_deleted_body_references'
]
