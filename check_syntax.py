import py_compile
import sys
import os

def check_structure(root_dir):
    print(f"Checking syntax for all Python files in: {root_dir}")
    error_count = 0
    file_count = 0
    
    for root, dirs, files in os.walk(root_dir):
        # Skip pycache and .git
        if '__pycache__' in dirs:
            dirs.remove('__pycache__')
        if '.git' in dirs:
            dirs.remove('.git')
        if '.vscode' in dirs:
            dirs.remove('.vscode')
            
        for file in files:
            if file.endswith('.py'):
                file_count += 1
                full_path = os.path.join(root, file)
                try:
                    py_compile.compile(full_path, doraise=True)
                except py_compile.PyCompileError as e:
                    print(f"\n[ERROR] Syntax error in {full_path}:")
                    print(e)
                    error_count += 1
                except Exception as e:
                    print(f"\n[ERROR] Failed to compile {full_path}:")
                    print(e)
                    error_count += 1
                    
    print(f"\nScanned {file_count} files.")
    if error_count == 0:
        print("All files passed syntax check.")
    else:
        print(f"Found {error_count} files with syntax errors.")

if __name__ == "__main__":
    # Assumes script is in the root of the add-in
    root_path = os.path.dirname(os.path.abspath(__file__))
    check_structure(root_path)
