import os
import datetime
import tempfile
import sys
import traceback

# Debug logging setup
LOG_FILE = os.path.join(tempfile.gettempdir(), 'ai_fusion_debug.log')

def log(msg):
    try:
        with open(LOG_FILE, 'a') as f:
            f.write(f"{datetime.datetime.now()} - {msg}\n")
    except:
        pass

log("=== AI FUSION ASSISTANT LOADING MODULE ===")
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.append(current_dir)

log(f"Added {current_dir} to sys.path")
log(f"Current sys.path: {sys.path}")

try:
    import config
    log("Imported config successfully")
except:
    log("FAILED to import config")
    log(traceback.format_exc())

try:
    from . import commands
    log("Imported commands successfully")
except:
    log("FAILED to import commands")
    log(traceback.format_exc())

try:
    from .lib import fusionAddInUtils as futil
    log("Imported fusionAddInUtils successfully")
except:
    log("FAILED to import fusionAddInUtils")
    log(traceback.format_exc())

def run(context):
    try:
        log("=== AI FUSION ASSISTANT STARTING (run) ===")
        # Check if commands loaded successfully
        if 'commands' not in globals():
            log("CRITICAL: commands module not loaded. Aborting run.")
            futil.handle_error('run', show_message_box=True)
            return

        # This will run the start function in each of your commands as defined in commands/__init__.py
        log("Calling commands.start()...")
        commands.start()
        log("commands.start() completed successfully.")

    except:
        log("CRITICAL ERROR IN RUN:")
        import traceback
        log(traceback.format_exc())
        # Surface the error in a message box so users can report it.
        futil.handle_error('run', show_message_box=True)


def stop(context):
    try:
        log("=== AI FUSION ASSISTANT STOPPING ===")
        # Remove all of the event handlers your app has created
        futil.clear_handlers()

        # This will run the start function in each of your commands as defined in commands/__init__.py
        commands.stop()
        log("Stopped successfully.")

    except:
        log("ERROR IN STOP:")
        import traceback
        log(traceback.format_exc())
        # Surface the error in a message box so users can report it.
        futil.handle_error('stop', show_message_box=True)