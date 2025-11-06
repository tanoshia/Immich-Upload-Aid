#!/usr/bin/env python3
"""
Simple Unix Epoch Date Fixer
============================
Simplified version for integration with fix_photo_timezones.sh
"""

import os
import subprocess
import json
from pathlib import Path
from datetime import datetime, timezone, timedelta
import pytz
import sys

def get_file_metadata(file_path):
    """Extract metadata from file using exiftool"""
    try:
        result = subprocess.run([
            'exiftool', '-j', 
            '-DateTimeOriginal', '-CreateDate', '-DateTime',
            '-ModifyDate', '-MediaCreateDate', '-MediaModifyDate',
            str(file_path)
        ], capture_output=True, text=True, check=True, timeout=10)
        
        metadata = json.loads(result.stdout)[0]
        return metadata
    except:
        return None

def parse_date(date_str, default_tz='US/Pacific'):
    """Parse date string into timezone-aware datetime"""
    if not date_str or date_str.startswith('0000:00:00'):
        return None
    
    try:
        dt = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
        
        # Reject corrupted dates
        current_year = datetime.now().year
        if dt.year < 1990 or dt.year > current_year + 5:
            return None
        
        # Apply default timezone
        tz = pytz.timezone(default_tz)
        return tz.localize(dt)
    except:
        return None

def is_unix_epoch_date(file_path):
    """Check if file has Unix epoch modification date"""
    try:
        stat = file_path.stat()
        mod_time = datetime.fromtimestamp(stat.st_mtime)
        return 1969 <= mod_time.year <= 1970
    except:
        return False

def get_best_date(file_path):
    """Get the best available date from metadata"""
    metadata = get_file_metadata(file_path)
    if not metadata:
        return None
    
    # Try date fields in priority order
    date_fields = ['DateTimeOriginal', 'CreateDate', 'DateTime', 'ModifyDate', 'MediaCreateDate', 'MediaModifyDate']
    
    for field in date_fields:
        date_str = metadata.get(field)
        if date_str:
            parsed_date = parse_date(date_str)
            if parsed_date:
                return parsed_date
    
    return None

def fix_unix_epoch_file(file_path):
    """Fix a single file with Unix epoch date"""
    if not is_unix_epoch_date(file_path):
        return False, "Not a Unix epoch file"
    
    best_date = get_best_date(file_path)
    if not best_date:
        return False, "No valid date found in metadata"
    
    try:
        # Set file modification time
        timestamp = best_date.timestamp()
        os.utime(file_path, (timestamp, timestamp))
        return True, f"Fixed: {best_date.strftime('%Y:%m:%d %H:%M:%S %z')}"
    except Exception as e:
        return False, f"Failed to set timestamp: {e}"

def fix_unix_epoch_directory(directory):
    """Fix all Unix epoch files in directory"""
    from tqdm import tqdm
    
    directory = Path(directory)
    if not directory.exists():
        print(f"❌ Directory not found: {directory}")
        return 0, 0
    
    # Supported extensions
    extensions = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tiff', '.tif', '.webp', '.dng', '.mov', '.mp4', '.m4v'}
    
    # Find all files
    files = []
    if directory.is_file():
        if directory.suffix.lower() in extensions:
            files.append(directory)
    else:
        for file_path in directory.rglob('*'):
            if (file_path.is_file() and 
                file_path.suffix.lower() in extensions and
                not file_path.name.startswith('.')):
                files.append(file_path)
    
    # Filter Unix epoch files
    unix_epoch_files = [f for f in files if is_unix_epoch_date(f)]
    
    if not unix_epoch_files:
        return 0, 0
    
    print(f"🔧 Fixing {len(unix_epoch_files)} Unix epoch files...")
    
    fixed = 0
    failed = 0
    
    # Use tqdm progress bar instead of individual file printouts
    with tqdm(unix_epoch_files, desc="Fixing Unix epoch files", unit="file",
              bar_format='{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}] {postfix}') as pbar:
        
        for file_path in pbar:
            success, message = fix_unix_epoch_file(file_path)
            if success:
                fixed += 1
            else:
                failed += 1
                # Only print failures for visibility
                tqdm.write(f"  ❌ {file_path.name}: {message}")
            
            # Update progress bar postfix with current stats
            pbar.set_postfix({"Fixed": fixed, "Failed": failed})
    
    return fixed, failed

def main():
    if len(sys.argv) != 2:
        print("Usage: python fix_unix_epoch_simple.py <directory>")
        sys.exit(1)
    
    directory = sys.argv[1]
    fixed, failed = fix_unix_epoch_directory(directory)
    
    if fixed > 0 or failed > 0:
        print(f"📊 Unix epoch fix results: {fixed} fixed, {failed} failed")
    
    return 0 if failed == 0 else 1

if __name__ == "__main__":
    sys.exit(main())