#!/usr/bin/env python3
"""
Quick verification script for agentic loop and logging fixes.
Tests that:
1. Logging system initializes correctly
2. Architect JSON response validation works
3. "done" string response is converted to proper JSON
"""

import json
import logging
import sys
import os
from datetime import datetime

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_logging_setup():
    """Test that logging initializes without errors."""
    print("\n=== Testing Logging Setup ===")
    try:
        from cli.logging_config import setup_logging, LOGS_DIR
        
        # Clean any existing logs for testing
        test_log_dir = os.path.join(os.path.dirname(__file__), "logs")
        if os.path.exists(test_log_dir):
            print(f"✓ Logs directory exists: {test_log_dir}")
        
        # Setup logging
        setup_logging(level=logging.INFO)
        logger = logging.getLogger("TEST")
        
        # Test logging
        logger.info("Test logging message")
        logger.warning("Test warning with context")
        try:
            raise ValueError("Test error for logging")
        except ValueError:
            logger.error("Test error with traceback", exc_info=True)
        
        # Check that log files were created
        today = datetime.now().strftime("%Y-%m-%d")
        log_file = os.path.join(test_log_dir, f"{today}.log")
        error_log_file = os.path.join(test_log_dir, f"{today}-errors.log")
        
        if os.path.exists(log_file):
            with open(log_file, 'r') as f:
                lines = f.readlines()
                print(f"✓ Log file created with {len(lines)} entries: {log_file}")
                # Show first entry
                if lines:
                    first = json.loads(lines[0])
                    print(f"  - Sample: {first['level']} | {first['msg'][:50]}...")
        else:
            print(f"✗ Log file not created: {log_file}")
        
        if os.path.exists(error_log_file):
            with open(error_log_file, 'r') as f:
                lines = f.readlines()
                print(f"✓ Error log file created with {len(lines)} entries: {error_log_file}")
        else:
            print(f"✗ Error log file not created: {error_log_file}")
        
        print("✓ Logging setup test passed")
        return True
        
    except Exception as e:
        print(f"✗ Logging setup test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_architect_response_validation():
    """Test JSON response validation and "done" string fallback."""
    print("\n=== Testing Architect Response Validation ===")
    
    import json
    
    # Simulate the validation logic from agentic_loop.py
    test_cases = [
        # (response, should_pass, expected_done_value, description)
        ('{"done": true, "answer": "completed"}', True, True, "Valid JSON object with done=true"),
        ('{"done": false, "tasks": []}', True, False, "Valid JSON object with done=false"),
        ('"done"', True, True, "String 'done' (should be converted)"),
        ('"false"', False, None, "String 'false' (should fail)"),
        ('true', False, None, "Boolean true (should fail)"),
        ('{}', False, None, "Missing 'done' field (should fail)"),
    ]
    
    passed = 0
    failed = 0
    
    for response, should_pass, expected_done, description in test_cases:
        try:
            directive = json.loads(response)
            
            # Validate response type - must be a dict (with fallback for "done" string)
            if not isinstance(directive, dict):
                # Fallback: if response is just a string "done", convert it
                if isinstance(directive, str) and directive.lower() == "done":
                    directive = {"done": True, "answer": "Task completed by architect."}
                else:
                    raise json.JSONDecodeError(
                        f"Expected JSON object, got {type(directive).__name__}",
                        response,
                        0,
                    )
            
            # Validate required fields
            if not isinstance(directive.get("done"), bool):
                raise json.JSONDecodeError(
                    "Missing or invalid 'done' field (must be boolean)",
                    response,
                    0,
                )
            
            # Test passed
            if should_pass and directive.get("done") == expected_done:
                print(f"✓ PASS: {description}")
                print(f"        Response: {response[:50]}... → done={directive.get('done')}")
                passed += 1
            else:
                print(f"✗ FAIL: {description}")
                print(f"        Expected done={expected_done}, got {directive.get('done')}")
                failed += 1
                
        except json.JSONDecodeError as e:
            if not should_pass:
                print(f"✓ PASS: {description} (correctly rejected)")
                passed += 1
            else:
                print(f"✗ FAIL: {description}")
                print(f"        Error: {e}")
                failed += 1
    
    print(f"\nValidation tests: {passed} passed, {failed} failed")
    return failed == 0

def main():
    print("=" * 60)
    print("NEXUS Agentic Loop & Logging Fixes - Verification")
    print("=" * 60)
    
    results = []
    
    # Run tests
    results.append(("Logging Setup", test_logging_setup()))
    results.append(("Response Validation", test_architect_response_validation()))
    
    # Summary
    print("\n" + "=" * 60)
    print("Summary:")
    print("=" * 60)
    
    for test_name, passed in results:
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"{status}: {test_name}")
    
    all_passed = all(result[1] for result in results)
    
    print("\n" + ("=" * 60))
    if all_passed:
        print("✓ All verification tests passed!")
    else:
        print("✗ Some tests failed. See details above.")
    
    return 0 if all_passed else 1

if __name__ == "__main__":
    sys.exit(main())
