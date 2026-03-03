#!/usr/bin/env python3
"""
Comprehensive logging system diagnostics.
Run this to verify the entire logging chain works.
"""

import os
import sys
import json
import logging
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def main():
    print("\n" + "="*80)
    print(" NEXUS LOGGING SYSTEM - COMPREHENSIVE DIAGNOSTICS")
    print("="*80)
    
    # 1. Check Python and environment
    print("\n[1/6] ENVIRONMENT")
    print(f"  Python: {sys.version}")
    print(f"  Platform: {sys.platform}")
    cwd = os.getcwd()
    print(f"  CWD: {cwd}")
    print(f"  Project root: {os.path.dirname(os.path.abspath(__file__))}")
    
    # 2. Check logs directory
    print("\n[2/6] LOGS DIRECTORY")
    from cli.logging_config import LOGS_DIR
    print(f"  LOGS_DIR: {LOGS_DIR}")
    print(f"  Exists: {os.path.exists(LOGS_DIR)}")
    print(f"  Is directory: {os.path.isdir(LOGS_DIR) if os.path.exists(LOGS_DIR) else 'N/A'}")
    if os.path.exists(LOGS_DIR):
        try:
            files = os.listdir(LOGS_DIR)
            print(f"  Files: {len(files)}")
            for f in sorted(files)[:5]:
                fpath = os.path.join(LOGS_DIR, f)
                size = os.path.getsize(fpath) if os.path.isfile(fpath) else 0
                print(f"    - {f} ({size} bytes)")
        except Exception as e:
            print(f"  ✗ Error listing files: {e}")
    
    # 3. Check logging configuration
    print("\n[3/6] LOGGING CONFIGURATION")
    from cli.logging_config import setup_logging
    
    print("  Calling setup_logging()...")
    setup_logging(level=logging.DEBUG)
    
    root_logger = logging.getLogger()
    print(f"  Root logger level: {logging.getLevelName(root_logger.level)}")
    print(f"  Handlers attached: {len(root_logger.handlers)}")
    for i, handler in enumerate(root_logger.handlers):
        print(f"    [{i}] {handler.__class__.__name__} (level={logging.getLevelName(handler.level)})")
    
    # 4. Create test log entries
    print("\n[4/6] CREATING TEST ENTRIES")
    logger = logging.getLogger("DIAGNOSTIC")
    
    test_entries = [
        ("debug", "Debug message test"),
        ("info", "Info message test"),
        ("warning", "Warning message test"),
        ("error", "Error message test"),
    ]
    
    for level, msg in test_entries:
        getattr(logger, level)(msg)
        print(f"  ✓ Logged {level.upper()}: {msg}")
    
    try:
        raise ValueError("Test exception for traceback")
    except ValueError:
        logger.error("Error with traceback", exc_info=True)
        print("  ✓ Logged ERROR with traceback")
    
    # 5. Verify log files created
    print("\n[5/6] VERIFYING LOG FILES")
    today = datetime.now().strftime("%Y-%m-%d")
    log_file = os.path.join(LOGS_DIR, f"{today}.log")
    error_log = os.path.join(LOGS_DIR, f"{today}-errors.log")
    
    log_exists = os.path.exists(log_file)
    error_exists = os.path.exists(error_log)
    
    print(f"  Main log file: {os.path.basename(log_file)}")
    print(f"    Exists: {log_exists}")
    if log_exists:
        with open(log_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        print(f"    Lines: {len(lines)}")
        
        # Check for startup message
        has_startup = False
        for line in lines:
            try:
                entry = json.loads(line)
                if "Logging setup complete" in entry.get('msg', ''):
                    has_startup = True
                    break
            except json.JSONDecodeError:
                pass
        print(f"    Has startup message: {has_startup}")
        
        # Show last entry
        if lines:
            try:
                last = json.loads(lines[-1])
                print(f"    Last entry: [{last.get('level')}] {last.get('name')}: {last.get('msg')[:50]}...")
            except json.JSONDecodeError:
                print("    Last entry: (invalid JSON)")
    
    print(f"  Error log file: {os.path.basename(error_log)}")
    print(f"    Exists: {error_exists}")
    if error_exists:
        with open(error_log, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        print(f"    Lines: {len(lines)}")
        
        # Check for traceback
        has_traceback = False
        for line in lines:
            try:
                entry = json.loads(line)
                if entry.get('exc'):
                    has_traceback = True
                    break
            except json.JSONDecodeError:
                pass
        print(f"    Has traceback: {has_traceback}")
    
    # 6. Test API helpers
    print("\n[6/6] API INTEGRATION")
    from interfaces.web_server import _read_log_file
    
    if log_exists:
        entries = _read_log_file(log_file)
        print(f"  _read_log_file() returned: {len(entries)} entries")
        
        # Check types
        levels = {}
        for e in entries:
            level = e.get('level', 'UNKNOWN')
            levels[level] = levels.get(level, 0) + 1
        print(f"  Entry distribution: {levels}")
    
    # Summary
    print("\n" + "="*80)
    all_ok = log_exists and error_exists
    if all_ok:
        print(" ✓ ALL CHECKS PASSED - Logging system is working!")
    else:
        print(" ✗ SOME CHECKS FAILED - See details above")
    print("="*80 + "\n")
    
    return 0 if all_ok else 1

if __name__ == "__main__":
    sys.exit(main())
