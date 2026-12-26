# feature_loader.py
# Dynamic feature loader for all feature modules
"""
This module dynamically loads all feature modules and makes their ACTIONS available.
Each feature module should expose:
- ACTIONS: dict mapping action names to functions
- DESCRIPTION: string describing the module

Feature function signature:
def action_function(context: dict, params: dict) -> dict:
    # context contains: 'design', 'root', helper functions
    # params contains: action-specific parameters
    # returns: {"ok": bool, "message": str, "created_bodies": list (optional)}
"""

import os
import importlib.util
import traceback

# Global dictionary of all loaded actions
ALL_ACTIONS = {}
FEATURE_DESCRIPTIONS = {}

def load_feature_module(module_path, module_name):
    """Load a single feature module and register its actions"""
    try:
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        
        # Get ACTIONS dict from module
        if hasattr(module, 'ACTIONS'):
            actions = getattr(module, 'ACTIONS')
            ALL_ACTIONS.update(actions)
            
            # Get description
            if hasattr(module, 'DESCRIPTION'):
                FEATURE_DESCRIPTIONS[module_name] = getattr(module, 'DESCRIPTION')
            
            return len(actions)
        return 0
    except:
        print(f"Failed to load {module_name}: {traceback.format_exc()}")
        return 0

def load_all_features(features_dir):
    """Load all feature modules from the features directory"""
    total_actions = 0
    
    # List all Python files in features directory
    if not os.path.exists(features_dir):
        print(f"Features directory not found: {features_dir}")
        return 0
    
    for filename in os.listdir(features_dir):
        if filename.endswith('.py') and filename != '__init__.py' and filename != 'placeholder_feature.py':
            module_path = os.path.join(features_dir, filename)
            module_name = filename[:-3]  # Remove .py extension
            
            count = load_feature_module(module_path, module_name)
            total_actions += count
            
            if count > 0:
                print(f"Loaded {count} actions from {module_name}")
    
    return total_actions

def get_action_documentation():
    """Get documentation for all loaded actions"""
    docs = []
    docs.append("LOADED FEATURE MODULES:")
    docs.append("")
    
    for module_name, description in sorted(FEATURE_DESCRIPTIONS.items()):
        docs.append(f"- {module_name}: {description}")
    
    docs.append("")
    docs.append(f"TOTAL ACTIONS AVAILABLE: {len(ALL_ACTIONS)}")
    docs.append("")
    docs.append("All actions can be called with natural language prompts.")
    
    return "\\n".join(docs)

def execute_action(action_name, context, params):
    """Execute a loaded action"""
    if action_name not in ALL_ACTIONS:
        return {"ok": False, "message": f"Action '{action_name}' not found"}
    
    try:
        action_func = ALL_ACTIONS[action_name]
        result = action_func(context, params)
        return result
    except:
        return {"ok": False, "message": f"Error executing {action_name}: {traceback.format_exc()}"}
