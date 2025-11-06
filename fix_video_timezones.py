#!/usr/bin/env python3
"""
FIX VIDEO TIMEZONE METADATA FOR IMMICH
=======================================

Fixes video timezone issues where videos recorded in PST/PDT show as UTC in Immich.
Features progress bars, comprehensive metadata updates, and safe backup/restore.

USAGE:
  python fix_video_timezones.py <directory> [--dry-run] [--zerofix] [--verbose]

KEY FEATURES:
- Progress bar shows real-time processing with success/error counts
- Updates ALL video date fields: CreateDate, ModifyDate, CreationDate, Track/Media dates
- Creates backups and restores on failure for safety
- Fixes Immich display issues by updating Keys:CreationDate field
- Handles zero dates (0000:00:00 00:00:00) with --zerofix flag
- Verbose mode shows detailed per-file output, default shows clean progress bars
- Comprehensive logging of all changes to video_timezone_fixes.log

EXAMPLES:
  python fix_video_timezones.py 2015v --dry-run                          # Dry run preview
  python fix_video_timezones.py 2015v                                   # Apply fixes
  python fix_video_timezones.py 2015v --timezone US/Pacific             # Specify timezone
  python fix_video_timezones.py 2015v --zerofix                         # Fix zero dates

WORKFLOW:
1. Scans directory for video files (.mov, .mp4, .m4v) - excludes Live Photos
2. Reads video metadata using exiftool
3. Compares File Modification Date timezone with video CreateDate
4. Identifies timezone mismatches or missing timezone info
5. Converts CreateDate from UTC to proper local timezone using File Modification Date timezone
6. Updates ALL video date fields comprehensively (CreateDate, CreationDate, Track/Media dates)
7. Creates backups and restores on failure
8. Cleans up temporary files
9. Logs all changes to video_timezone_fixes.log

SUPPORTED FILE TYPES:
- Processed: .mov, .mp4, .m4v (regular videos only)
- Excluded: Live Photo .mov files (handled by prepare_video_folders.py)
- Note: This script typically processes videos in {year}v folders created by prepare_video_folders.py

SPECIAL FILE HANDLING:
- Live Photos: Should be excluded before this script runs (handled by prepare_video_folders.py)
- Zero Dates: Videos with 0000:00:00 00:00:00 timestamps (requires --zerofix flag)
- Timezone Issues: Videos with UTC timestamps but local file modification times
- Multiple Formats: Format-specific metadata field handling for MOV vs MP4

SPACE REQUIREMENTS:
- Backup files: Temporary .backup files during processing (cleaned up automatically)
- Temp files: Temporary _temp files during exiftool processing (cleaned up automatically)
- Log files: Minimal space for video_timezone_fixes.log
- No extra space needed for video content (metadata-only changes)

ASSUMPTIONS:
- File modification time represents original video timestamp with correct timezone
- Videos with missing/incorrect timezone info are from cameras/phones
- CreateDate field contains the actual recording time (possibly in UTC)
- exiftool is installed and available in PATH
- Videos are in {year}v folders (created by prepare_video_folders.py)
- Live Photos have already been excluded from processing

TECHNICAL DETAILS:
- Uses exiftool for metadata reading/writing
- Preserves file modification timestamps with -P flag
- Creates .backup files for safety (removed unless --keep-backup)
- Handles both timezone corrections and zero date fixes
- Supports multiple video formats with format-specific handling
- Updates ALL video date fields: CreateDate, ModifyDate, CreationDate, Track/Media dates
- Robust error recovery: restores original files on failure
- Comprehensive logging with success/failure tracking

OUTPUT:
- Dry run: Shows detected issues without making changes
- Fix mode: Reports each video processed and corrections made
- Summary of total videos processed and fixed
- Error handling with backup restoration on failures
- Detailed logs in video_timezone_fixes.log

Script to fix video timezone issues by comparing file modification time with video metadata.
This addresses the issue where videos store UTC time internally but lose timezone info.
Designed to work with {year}v folders created by prepare_video_folders.py.
"""

import os
import subprocess
import json
from pathlib import Path
from datetime import datetime, timezone
import pytz
from tqdm import tqdm

# Log file for tracking all video timezone fixes
VIDEO_LOG_FILE = Path("video_timezone_fixes.log")

def calculate_directory_size(directory):
    """Calculate total size of all video files in directory and subdirectories"""
    video_extensions = {'.mov', '.mp4', '.m4v'}
    total_size = 0
    file_count = 0
    
    for root, dirs, files in os.walk(directory):
        for file in files:
            if Path(file).suffix.lower() in video_extensions:
                file_path = Path(root) / file
                try:
                    size = file_path.stat().st_size
                    total_size += size
                    file_count += 1
                except Exception as e:
                    print(f"  ⚠️  Warning: Could not get size for {file_path}: {e}")
    
    return total_size, file_count

def format_size(size_bytes):
    """Format size in bytes to human readable format"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.2f} PB"

def get_video_metadata(file_path):
    """Get video metadata using exiftool"""
    try:
        result = subprocess.run([
            'exiftool', '-j', '-CreateDate', '-ModifyDate', '-FileModifyDate', str(file_path)
        ], capture_output=True, text=True, check=True)
        
        metadata = json.loads(result.stdout)[0]
        return metadata
    except (subprocess.CalledProcessError, json.JSONDecodeError, IndexError) as e:
        print(f"Error reading metadata for {file_path}: {e}")
        return None

def parse_exiftool_date(date_str):
    """Parse exiftool date string to datetime object"""
    if not date_str:
        return None
    
    # Handle different date formats from exiftool
    formats = [
        "%Y:%m:%d %H:%M:%S%z",      # With timezone
        "%Y:%m:%d %H:%M:%S",        # Without timezone
        "%Y:%m:%d %H:%M:%S.%f",     # With microseconds
    ]
    
    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    
    return None

def log_video_fix(file_path, original_mtime, original_create_date, new_datetime, fix_type, success=True, error_msg=""):
    """Log video timezone fix details"""
    timestamp = datetime.now().isoformat()
    
    with open(VIDEO_LOG_FILE, "a") as log:
        log.write(f"VIDEO FIX: {timestamp}\n")
        log.write(f"  File: {file_path}\n")
        log.write(f"  Original File Modification Time: {original_mtime}\n")
        log.write(f"  Original CreateDate: {original_create_date}\n")
        log.write(f"  Fix Type: {fix_type}\n")
        if success:
            log.write(f"  Action: Set CreateDate to {new_datetime}\n")
            log.write(f"  Status: SUCCESS\n")
        else:
            log.write(f"  Status: FAILED - {error_msg}\n")
        log.write(f"\n")

def fix_video_timezone(file_path, target_timezone="US/Pacific", keep_backup=False, zero_fix=False, verbose=False):
    """Fix video timezone by comparing file mtime with video create date"""
    
    metadata = get_video_metadata(file_path)
    if not metadata:
        return False, "No metadata"
    
    # Get file modification time (this usually preserves the original timezone)
    file_mtime = os.path.getmtime(file_path)
    file_dt = datetime.fromtimestamp(file_mtime, pytz.timezone(target_timezone))
    original_mtime_str = file_dt.isoformat()
    
    # Get video create date (usually in UTC without timezone)
    create_date_str = metadata.get('CreateDate')
    if not create_date_str:
        return False, "No CreateDate"
    
    create_dt = parse_exiftool_date(create_date_str)
    
    # Check for zero date (0000:00:00 00:00:00)
    is_zero_date = create_date_str and create_date_str.startswith('0000:00:00')
    
    if not create_dt and not is_zero_date:
        return False, f"Could not parse CreateDate '{create_date_str}'"
    
    # Handle zero dates with --zerofix flag
    if is_zero_date:
        if not zero_fix:
            return False, "Zero date (use --zerofix)"
        else:
            if verbose:
                tqdm.write(f"Zero date detected in {file_path}:")
                tqdm.write(f"  File mtime: {file_dt.isoformat()}")
                tqdm.write(f"  Video CreateDate: {create_date_str}")
                tqdm.write(f"  Fix: Setting CreateDate to File Modification Date/Time")
            
            # Use file modification time as the create date
            corrected_dt = file_dt
            corrected_date_iso = corrected_dt.isoformat()
    else:
        # Normal timezone fixing logic
        # If create date has no timezone, assume it's UTC
        if create_dt.tzinfo is None:
            create_dt = create_dt.replace(tzinfo=timezone.utc)
        
        # Convert both to UTC for comparison
        file_utc = file_dt.astimezone(timezone.utc)
        create_utc = create_dt.astimezone(timezone.utc)
        
        # Check if they're significantly different (more than 1 hour) OR if create date lacks timezone
        diff_seconds = abs((create_utc - file_utc).total_seconds())
        lacks_timezone = create_date_str and '+' not in create_date_str and '-' not in create_date_str[-6:]
        
        if not (diff_seconds > 3600 or lacks_timezone):
            return False, "No fix needed"  # No fix needed
        
        # CORRECT APPROACH: Extract timezone from File Modification Date and apply it to CreateDate time
        # The CreateDate time (hour:minute:second) is usually correct, but timezone info is missing/wrong
        file_timezone = file_dt.tzinfo
        
        if verbose:
            tqdm.write(f"Timezone issue detected in {file_path}:")
            tqdm.write(f"  File mtime: {file_dt.isoformat()}")
            tqdm.write(f"  Video CreateDate: {create_dt.isoformat() if create_dt else create_date_str}")
            tqdm.write(f"  Fix: Applying timezone {file_timezone} to CreateDate time")
        
        if lacks_timezone or create_dt.tzinfo is None:
            # CreateDate has no timezone - assume it's UTC and convert to file's timezone
            # This is the common case: CreateDate is stored as UTC time without timezone info
            create_utc = create_dt.replace(tzinfo=timezone.utc)
            corrected_dt = create_utc.astimezone(file_timezone)
        else:
            # CreateDate has timezone but it's likely wrong
            # Convert from whatever timezone it has to the file's timezone
            corrected_dt = create_dt.astimezone(file_timezone)
        
        corrected_date_iso = corrected_dt.isoformat()
    
    # Common fixing logic for both zero dates and timezone issues
    # Create backup filename
    backup_path = str(file_path) + ".backup"
    # Keep the original extension for ffmpeg to recognize the format
    temp_path = str(file_path).replace(file_path.suffix, f"_temp{file_path.suffix}")
    
    try:
        # Create backup
        subprocess.run(['cp', str(file_path), backup_path], check=True, capture_output=True)
        
        # Use exiftool with minimal changes to preserve timezone info
        # Format date for exiftool (YYYY:MM:DD HH:MM:SS±HH:MM)
        exiftool_date = corrected_dt.strftime("%Y:%m:%d %H:%M:%S%z")
        
        # Copy to temp file first, then modify
        subprocess.run(['cp', str(file_path), temp_path], check=True, capture_output=True)
        
        result = subprocess.run([
            'exiftool', '-overwrite_original',
            '-P',  # Preserve file modification date
            f'-CreateDate={exiftool_date}',
            f'-ModifyDate={exiftool_date}',
            f'-CreationDate={exiftool_date}',  # Fix the Keys:CreationDate field that Immich uses
            f'-TrackCreateDate={exiftool_date}',  # Fix track-level dates too
            f'-TrackModifyDate={exiftool_date}',
            f'-MediaCreateDate={exiftool_date}',
            f'-MediaModifyDate={exiftool_date}',
            temp_path
        ], capture_output=True, text=True)
        
        if result.returncode != 0:
            if verbose:
                tqdm.write(f"  ❌ Exiftool error: {result.stderr}")
            raise subprocess.CalledProcessError(result.returncode, 'exiftool')
        
        # Replace original with fixed version
        subprocess.run(['mv', temp_path, str(file_path)], check=True, capture_output=True)
        
        # Restore original file modification timestamp (mv command overwrites it)
        os.utime(file_path, (original_atime, original_mtime_raw))
        
        # Log successful fix
        fix_type = "Zero date fix" if is_zero_date else "Timezone correction"
        log_video_fix(file_path, original_mtime_str, create_date_str, exiftool_date, fix_type, True)
        
        # Remove backup unless user wants to keep it
        if not keep_backup:
            subprocess.run(['rm', backup_path], check=True, capture_output=True)
        elif verbose:
            tqdm.write(f"  💾 Backup saved as: {backup_path}")
        
        original_date_str = create_dt.isoformat() if create_dt else create_date_str
        if verbose:
            tqdm.write(f"  ✅ Fixed: Set {file_path} creation_time from\t{original_date_str}  to  {corrected_date_iso}")
        return True, "Fixed"
        
    except subprocess.CalledProcessError as e:
        if verbose:
            tqdm.write(f"  ❌ Failed to fix: {e}")
        
        # Restore from backup if something went wrong
        if os.path.exists(backup_path):
            subprocess.run(['mv', backup_path, str(file_path)], capture_output=True)
            if verbose:
                tqdm.write(f"  🔄 Restored from backup")
        
        # Clean up temp file if it exists
        if os.path.exists(temp_path):
            subprocess.run(['rm', temp_path], capture_output=True)
        
        # Log failed fix
        fix_type = "Zero date fix" if is_zero_date else "Timezone correction"
        log_video_fix(file_path, original_mtime_str, create_date_str, "", fix_type, False, str(e))
        
        # Clean up any exiftool temp files
        exiftool_temp = str(file_path) + "_exiftool_tmp"
        if os.path.exists(exiftool_temp):
            subprocess.run(['rm', exiftool_temp], capture_output=True)
        
        return False, f"Error: {e}"

def cleanup_temp_files(directory):
    """Clean up any leftover temporary files from previous runs"""
    import time
    base_path = Path(directory)
    
    temp_patterns = ['*_temp.*', '*.backup', '*_exiftool_tmp*']
    cleaned_count = 0
    
    print(f"Cleaning up temporary files in {directory}...")
    
    for pattern in temp_patterns:
        for temp_file in base_path.rglob(pattern):
            if temp_file.is_file():
                try:
                    temp_file.unlink()
                    print(f"  Removed: {temp_file.name}")
                    cleaned_count += 1
                    # Small delay to prevent overwhelming macOS
                    time.sleep(0.05)
                except Exception as e:
                    print(f"  Error removing {temp_file.name}: {e}")
    
    if cleaned_count == 0:
        print("  No temporary files found")
    else:
        print(f"  Cleaned up {cleaned_count} temporary files")
        # Give macOS time to process deletions
        time.sleep(0.5)
    
    return cleaned_count

def scan_and_fix_videos(directory, target_timezone="US/Pacific", dry_run=True, keep_backup=False, zero_fix=False, verbose=False):
    """Scan directory for videos and fix timezone issues"""
    
    video_extensions = {'.mov', '.mp4', '.m4v'}
    fixed_count = 0
    total_count = 0
    
    if verbose:
        print(f"Scanning {directory} for video timezone issues...")
        print(f"Target timezone: {target_timezone}")
        print(f"Dry run: {dry_run}")
        print("-" * 50)
    
    # First pass: count total videos
    all_videos = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if Path(file).suffix.lower() in video_extensions:
                all_videos.append(Path(root) / file)
    
    if not all_videos:
        print(f"No videos found in {directory}")
        return
    
    print(f"Processing {len(all_videos)} videos in {directory}...")
    
    # Calculate initial directory size
    if verbose:
        print("📊 Calculating initial directory size...")
    initial_size, initial_file_count = calculate_directory_size(directory)
    print(f"Initial: {format_size(initial_size)} ({initial_size:,} bytes), {initial_file_count:,} videos")
    
    # Process with progress bar
    with tqdm(total=len(all_videos), desc="Processing videos", unit="video", 
              bar_format='{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}] {postfix}') as pbar:
        
        for file_path in all_videos:
            total_count += 1
            
            if not dry_run:
                success, message = fix_video_timezone(file_path, target_timezone, keep_backup, zero_fix, verbose)
                if success:
                    fixed_count += 1
                pbar.set_postfix({"Fixed": fixed_count, "Errors": total_count - fixed_count})
            else:
                # Just check and report in verbose mode
                if verbose:
                    metadata = get_video_metadata(file_path)
                    if metadata:
                        create_date = metadata.get('CreateDate', 'N/A')
                        file_mtime = datetime.fromtimestamp(
                            os.path.getmtime(file_path), 
                            pytz.timezone(target_timezone)
                        )
                        tqdm.write(f"{file_path}")
                        tqdm.write(f"  CreateDate: {create_date}")
                        tqdm.write(f"  File mtime: {file_mtime.isoformat()}")
            
            pbar.update(1)
    
    print("-" * 50)
    print(f"Processed {total_count} videos")
    if not dry_run:
        print(f"Fixed {fixed_count} videos")
        
        # re-print initial directory size
        print(f"\n📊 SIZE CHANGE ANALYSIS: (for {directory}) ")
        print(f"  Initial\t{format_size(initial_size)} ({initial_size:,} bytes), \t{initial_file_count:,} videos")
        # Calculate final directory size and compare
        final_size, final_file_count = calculate_directory_size(directory)
        print(f"  Final \t{format_size(final_size)} ({final_size:,} bytes), \t{final_file_count:,} videos")
        
        # Size comparison
        size_diff = final_size - initial_size
        file_count_diff = final_file_count - initial_file_count
        print(f"  Size change: {format_size(abs(size_diff))} ({'↓' if size_diff < 0 else '↑' if size_diff > 0 else '='} {size_diff:+,} bytes)")
        print(f"  File count change: {file_count_diff:+,} files")
        
        # Warnings for significant changes
        size_change_percent = (abs(size_diff) / initial_size * 100) if initial_size > 0 else 0
        
        if file_count_diff != 0:
            print(f"⚠️  WARNING: File count changed! Expected 0, got {file_count_diff:+,}")
        
        if size_change_percent > 5.0:  # More than 5% change
            print(f"⚠️  WARNING: Significant size change detected!")
            print(f"   Change: {size_change_percent:.1f}% of original size")
            print(f"   This may indicate file corruption or unexpected optimization")
            print(f"   Consider investigating individual files or restoring from backup")
        elif size_change_percent > 1.0:  # More than 1% change
            print(f"ℹ️  INFO: Moderate size change detected ({size_change_percent:.1f}%)")
            print(f"   This could be due to metadata optimization or cleanup")
        elif size_change_percent > 0.0:  # More than 0% change
            print(f"✅ Size change is minimal ({size_change_percent:.2f}%) - likely just metadata updates")
        else:
            print(f"✅ No size changes (Δ{size_change_percent:.2f}%)")
    else:
        print("(Size analysis skipped in dry-run mode)")

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Fix video timezone issues")
    parser.add_argument("directory", help="Directory to scan for videos")
    parser.add_argument("--timezone", default="US/Pacific", help="Target timezone (default: US/Pacific)")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without fixing files")
    parser.add_argument("--keep-backup", action="store_true", help="Keep backup files (.backup extension)")
    parser.add_argument("--zerofix", action="store_true", help="Fix videos with zero dates (0000:00:00 00:00:00) by setting CreateDate to File Modification Date/Time")
    parser.add_argument("--verbose", action="store_true", help="Show detailed output for each video processed")
    
    args = parser.parse_args()
    
    if not Path(args.directory).exists():
        print(f"Error: Directory {args.directory} does not exist")
        exit(1)
    
    scan_and_fix_videos(args.directory, args.timezone, dry_run=args.dry_run, keep_backup=args.keep_backup, zero_fix=args.zerofix, verbose=args.verbose)