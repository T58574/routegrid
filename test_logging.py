#!/usr/bin/env python3
"""
Test script to verify logging system works after the fixes.
Run this to generate test logs and verify they appear.
"""

import sys
import os
import logging
import json
from datetime import datetime

# Add project to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_logging():
    """Test that logging creates files and entries."""
    print("\n" + "="*70)
    print("NEXUS LOGGING TEST")
    print("="*70)
    
    # Import and setup logging
    from cli.logging_config import setup_logging, LOGS_DIR
    
    print(f"\n📁 Logs directory: {LOGS_DIR}")
    print(f"📁 Directory exists: {os.path.exists(LOGS_DIR)}")
    
    # Setup logging
    print("\n🔧 Setting up logging...")
    setup_logging(level=logging.DEBUG)
    
    # Get a test logger
    logger = logging.getLogger("TEST")
    
    # Log various levels
    print("\n📝 Creating test log entries...")
    logger.debug("Debug message")
    logger.info("Info message - basic test")
    logger.warning("Warning message - testing warning level")
    logger.error("Error message - testing error level")
    
    try:
        raise ValueError("Test error for logging")
    except ValueError:
        logger.error("Error with traceback", exc_info=True)
    
    # Check log files were created
    today = datetime.now().strftime("%Y-%m-%d")
    log_file = os.path.join(LOGS_DIR, f"{today}.log")
    error_log_file = os.path.join(LOGS_DIR, f"{today}-errors.log")
    
    print("\n✓ Checking log files...")
    
    if os.path.exists(log_file):
        with open(log_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        print(f"✓ Main log file created: {log_file}")
        print(f"  - Entries: {len(lines)}")
        if lines:
            try:
                first_entry = json.loads(lines[0])
                print(f"  - First entry level: {first_entry.get('level')}")
                print(f"  - First entry msg: {first_entry.get('msg')[:50]}...")
            except json.JSONDecodeError as e:
                print(f"  ⚠ First entry not valid JSON: {e}")
        
        # Check for startup confirmation
        startup_found = False
        for line in lines:
            try:
                entry = json.loads(line)
                if "Logging setup complete" in entry.get('msg', ''):
                    startup_found = True
                    print("✓ Startup logging message found!")
                    break
            except json.JSONDecodeError:
                pass
        if not startup_found:
            print("⚠ Startup logging message NOT found in logs")
    else:
        print(f"✗ Main log file NOT created: {log_file}")
    
    if os.path.exists(error_log_file):
        with open(error_log_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        print(f"✓ Error log file created: {error_log_file}")
        print(f"  - Error entries: {len(lines)}")
        if lines:
            try:
                entry = json.loads(lines[0])
                has_exc = 'exc' in entry
                print(f"  - Has traceback: {has_exc}")
            except json.JSONDecodeError:
                print("  ⚠ Error entries not valid JSON")
    else:
        print(f"✗ Error log file NOT created: {error_log_file}")
    
    # Test API endpoints
    print("\n" + "="*70)
    print("Testing API Endpoints")
    print("="*70)
    
    # Import API helper
    from interfaces.web_server import _read_log_file
    
    entries = _read_log_file(log_file)
    print(f"\n✓ /api/logs/{{date}} would return {len(entries)} entries")
    
    # Check logs are JSON parseable
    print("\n✓ Log file parsing:")
    with open(log_file, 'r', encoding='utf-8') as f:
        valid = 0
        invalid = 0
        for line in f:
            try:
                json.loads(line)
                valid += 1
            except json.JSONDecodeError:
                invalid += 1
    print(f"  - Valid JSON entries: {valid}")
    print(f"  - Invalid entries: {invalid}")
    
    print("\n" + "="*70)
    if os.path.exists(log_file) and os.path.exists(error_log_file):
        print("✓ LOGGING TEST PASSED")
        print("="*70)
        return True
    else:
        print("✗ LOGGING TEST FAILED")
        print("="*70)
        return False

if __name__ == "__main__":
    success = test_logging()
    sys.exit(0 if success else 1)
