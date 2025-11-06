#!/usr/bin/env python3
"""
FIX PHOTO TIMEZONE METADATA FOR IMMICH
=======================================

Fixes photo timezone issues where images lack proper EXIF creation dates,
causing Immich to display incorrect timestamps based on file modification dates.

USAGE:
  python fix_photo_timezones.py <directory> [--dry-run] [--replace] [--direct] [--verbose]

KEY FEATURES:
- Progress bar shows real-time processing with success/error counts
- Updates EXIF DateTimeOriginal field with proper timezone information
- Safe mode: copies photos needing fixes to {year}p folders (default)
- Replace mode: fixes photos directly in original folders (--replace)
- Creates backups and restores on failure for safety
- Handles images missing creation date metadata
- Preserves original file modification timestamps
- Detailed logging of all changes made

EXAMPLES:
  python fix_photo_timezones.py 2021 --direct --dry-run                # Dry run preview
  python fix_photo_timezones.py 2021 --direct                          # Safe mode: copy to 2021p/
  python fix_photo_timezones.py 2021 --direct --replace                # Replace mode: fix originals
  python fix_photo_timezones.py ./Images                               # Safe mode: all years
  python fix_photo_timezones.py ./Images --replace                     # Replace mode: all years

PROCESSING MODES:
1. Dry Run (--dry-run): Preview what photos would be fixed without changes
2. Safe Mode (default): Copy photos needing fixes to {year}p folders, fix copies
3. Replace Mode (--replace): Fix photos directly in original folders

WORKFLOW:
1. Scans directory for supported image files
2. Reads image metadata using exiftool
3. Identifies images missing DateTimeOriginal but having File Modification Date
4. Safe mode: Copies only photos needing fixes to {year}p folders, then fixes copies
5. Replace mode: Fixes photos directly in original folders
6. Creates backups and restores on failure
7. Preserves file modification timestamps
8. Logs all changes to photo_timezone_fixes.log

SUPPORTED FILE TYPES:
- Supported: .jpg, .jpeg, .png, .heic, .heif, .tiff, .tif, .webp
- Excluded: .bmp (no EXIF support), .aae (metadata only), Live Photo .mov files

SPECIAL FILE HANDLING:
- BMP files: Skipped entirely (no EXIF metadata support)
- AAE files: Ignored (Apple metadata files)
- Live Photos: MOV companions excluded (HEIC file represents the Live Photo)
- HEIC files: Full EXIF support with timezone handling
- Social media photos: Primary target (often missing DateTimeOriginal)

SPACE REQUIREMENTS:
- Safe mode: Requires ~2x space for photos needing fixes (temporary {year}p folders)
- Replace mode: No extra space needed (modifies originals directly)
- Backup files: Temporary .backup files during processing (cleaned up automatically)
- Log files: Minimal space for photo_timezone_fixes.log

TECHNICAL DETAILS:
- Uses exiftool for metadata reading/writing
- Preserves file modification timestamps with -P flag and verification
- Creates .backup files for safety (removed unless --keep-backup)
- Updates EXIF fields: DateTimeOriginal, OffsetTimeOriginal
- Robust error recovery: restores original files/timestamps on failure
- Single-pass processing: identifies and copies only photos needing fixes
- Comprehensive logging of all operations with success/failure tracking

ASSUMPTIONS:
- File modification time represents original photo timestamp with correct timezone
- Photos missing DateTimeOriginal are from social media or similar sources
- exiftool is installed and available in PATH
- Sufficient disk space for safe mode operations (up to 2x for photos needing fixes)
- Year folders follow YYYY naming convention (2015, 2016, etc.)
"""

import os
import subprocess
import json
from pathlib import Path
from datetime import datetime, timezone
import pytz
from tqdm import tqdm

# Log file for tracking all photo timezone fixes
PHOTO_LOG_FILE = Path("photo_timezone_fixes.log")

def get_image_metadata(file_path):
    """Get image metadata using exiftool"""
    try:
        result = subprocess.run([
            'exiftool', '-j', '-DateTimeOriginal', '-DateTime', '-CreateDate', 
            '-FileModifyDate', str(file_path)
        ], capture_output=True, text=True, check=True)
        
        metadata = json.loads(result.stdout)[0]
        return metadata
    except (subprocess.CalledProcessError, json.JSONDecodeError, IndexError) as e:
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

def log_photo_fix(file_path, original_mtime, new_datetime, timezone_offset, success=True, error_msg=""):
    """Log photo timezone fix details"""
    timestamp = datetime.now().isoformat()
    
    with open(PHOTO_LOG_FILE, "a") as log:
        log.write(f"PHOTO FIX: (at {timestamp})\n")
        log.write(f"  File: ./{file_path}\n")
        log.write(f"  Original File Modification Time: {original_mtime}\n")
        if success:
            log.write(f"  Action: Set DateTimeOriginal to {new_datetime}\n")
            log.write(f"  Timezone Offset: {timezone_offset}\n")
            log.write(f"  Status: SUCCESS\n")
        else:
            log.write(f"  Status: FAILED - {error_msg}\n")
        log.write(f"\n")

def fix_photo_timezone(file_path, target_timezone="US/Pacific", keep_backup=False, verbose=False):
    """Fix photo timezone by setting DateTimeOriginal from file modification date"""
    
    # Skip BMP files - they typically don't support EXIF data
    if file_path.suffix.lower() == '.bmp':
        return False, "BMP files don't support EXIF metadata"
    
    metadata = get_image_metadata(file_path)
    if not metadata:
        return False, "No metadata"
    
    # Check if DateTimeOriginal already exists
    datetime_original = metadata.get('DateTimeOriginal')
    if datetime_original and datetime_original != '0000:00:00 00:00:00':
        return False, "DateTimeOriginal exists"
    
    # Get file modification time (this usually preserves the original timezone)
    file_mtime = os.path.getmtime(file_path)
    file_dt = datetime.fromtimestamp(file_mtime, pytz.timezone(target_timezone))
    original_mtime_str = file_dt.isoformat()
    
    # Store original timestamps for restoration if needed
    original_stat = file_path.stat()
    original_atime = original_stat.st_atime
    original_mtime_raw = original_stat.st_mtime
    
    if verbose:
        tqdm.write(f"Missing DateTimeOriginal in {file_path}:")
        tqdm.write(f"  File mtime: {file_dt.isoformat()}")
        tqdm.write(f"  Fix: Setting DateTimeOriginal to File Modification Date/Time")
    
    # Format date for exiftool (YYYY:MM:DD HH:MM:SS±HH:MM)
    exiftool_date = file_dt.strftime("%Y:%m:%d %H:%M:%S%z")
    
    # Create backup filename
    backup_path = str(file_path) + ".backup"
    
    try:
        # Create backup with metadata preservation
        import shutil
        shutil.copy2(file_path, backup_path)
        
        # Use exiftool to set only the essential fields for Immich
        # Immich primarily uses DateTimeOriginal, so we focus on that + timezone info
        
        # Extract timezone offset for separate offset fields
        timezone_offset = file_dt.strftime("%z")  # e.g., "-0800"
        timezone_offset_formatted = f"{timezone_offset[:3]}:{timezone_offset[3:]}"  # e.g., "-08:00"
        date_without_tz = file_dt.strftime("%Y:%m:%d %H:%M:%S")  # Without timezone
        
        result = subprocess.run([
            'exiftool', '-overwrite_original',
            '-P',  # Preserve file modification date
            f'-DateTimeOriginal={date_without_tz}',
            f'-OffsetTimeOriginal={timezone_offset_formatted}',
            str(file_path)
        ], capture_output=True, text=True)
        
        if result.returncode != 0:
            if verbose:
                tqdm.write(f"  ❌ Exiftool error: {result.stderr}")
            log_photo_fix(file_path, original_mtime_str, "", "", False, result.stderr)
            raise subprocess.CalledProcessError(result.returncode, 'exiftool')
        
        # Verify the file modification time wasn't changed (exiftool -P should preserve it)
        current_mtime = os.path.getmtime(file_path)
        if abs(current_mtime - original_mtime_raw) > 1:  # Allow 1 second tolerance
            if verbose:
                tqdm.write(f"  ⚠️  File modification time changed, restoring...")
            # Restore original timestamps
            os.utime(file_path, (original_atime, original_mtime_raw))
        
        # Log successful fix
        log_photo_fix(file_path, original_mtime_str, date_without_tz, timezone_offset_formatted, True)
        
        # Remove backup unless user wants to keep it
        if not keep_backup:
            os.remove(backup_path)
        elif verbose:
            tqdm.write(f"  💾 Backup saved as: {backup_path}")
        
        if verbose:
            tqdm.write(f"  ✅ Fixed: Set DateTimeOriginal to {exiftool_date}")
        return True, "Fixed"
        
    except subprocess.CalledProcessError as e:
        if verbose:
            tqdm.write(f"  ❌ Failed to fix: {e}")
        
        # Log failed fix
        log_photo_fix(file_path, original_mtime_str, "", "", False, str(e))
        
        # Restore from backup if something went wrong
        if os.path.exists(backup_path):
            # Use shutil.move to preserve metadata
            import shutil
            shutil.move(backup_path, str(file_path))
            if verbose:
                tqdm.write(f"  🔄 Restored from backup with original timestamps")
        else:
            # If backup doesn't exist but file was modified, try to restore timestamps
            try:
                os.utime(file_path, (original_atime, original_mtime_raw))
                if verbose:
                    tqdm.write(f"  🔄 Restored original file timestamps")
            except Exception as restore_error:
                if verbose:
                    tqdm.write(f"  ⚠️  Could not restore timestamps: {restore_error}")
        
        return False, f"Error: {e}"

def copy_photos_needing_fixes(source_folder, target_folder, target_timezone="US/Pacific", verbose=False):
    """Copy only photos that need timezone fixes to target folder"""
    import shutil
    
    image_extensions = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tiff', '.tif', '.webp'}
    # Note: BMP files excluded as they don't support EXIF metadata
    
    print(f"🔍 Identifying photos needing timezone fixes...")
    
    # Find all photos that need fixing in a single pass
    photos_needing_fixes = []
    all_images = []
    for root, dirs, files in os.walk(source_folder):
        for file in files:
            if Path(file).suffix.lower() in image_extensions:
                all_images.append(Path(root) / file)
    
    if not all_images:
        print(f"No images found in {source_folder}")
        return 0
    
    # Check which photos need fixing
    with tqdm(all_images, desc="Checking photos", unit="photo") as pbar:
        for file_path in pbar:
            metadata = get_image_metadata(file_path)
            if metadata:
                datetime_original = metadata.get('DateTimeOriginal')
                if not datetime_original or datetime_original == '0000:00:00 00:00:00':
                    photos_needing_fixes.append(file_path)
    
    if not photos_needing_fixes:
        print(f"✅ No photos need timezone fixes")
        return 0
    
    print(f"📁 Creating {target_folder} and copying {len(photos_needing_fixes)} photos...")
    
    # Remove existing target folder
    if target_folder.exists():
        shutil.rmtree(target_folder)
    
    copied_count = 0
    with tqdm(photos_needing_fixes, desc="Copying photos", unit="photo") as pbar:
        for photo_path in pbar:
            try:
                # Get relative path from source folder
                rel_path = photo_path.relative_to(source_folder)
                target_path = target_folder / rel_path
                
                # Create target directory
                target_path.parent.mkdir(parents=True, exist_ok=True)
                
                # Copy with metadata preservation
                shutil.copy2(photo_path, target_path)
                copied_count += 1
                
                if verbose:
                    tqdm.write(f"  Copied: {rel_path}")
                    
            except Exception as e:
                if verbose:
                    tqdm.write(f"  ❌ Failed to copy {photo_path}: {e}")
    
    print(f"✅ Copied {copied_count} photos to {target_folder}")
    return copied_count

def scan_and_fix_photos(directory, target_timezone="US/Pacific", dry_run=True, keep_backup=False, verbose=False):
    """Scan directory for photos and fix timezone issues"""
    
    image_extensions = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tiff', '.tif', '.webp'}
    # Note: BMP files excluded as they don't support EXIF metadata
    fixed_count = 0
    total_count = 0
    
    if verbose:
        print(f"Scanning {directory} for photo timezone issues...")
        print(f"Target timezone: {target_timezone}")
        print(f"Dry run: {dry_run}")
        print("-" * 50)
    
    # First pass: count total images
    all_images = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if Path(file).suffix.lower() in image_extensions:
                all_images.append(Path(root) / file)
    
    if not all_images:
        print(f"No images found in {directory}")
        return
    
    print(f"Processing {len(all_images)} images in {directory}...")
    
    # Process with progress bar
    with tqdm(total=len(all_images), desc="Processing images", unit="image", 
              bar_format='{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}] {postfix}') as pbar:
        
        for file_path in all_images:
            total_count += 1
            
            if not dry_run:
                success, message = fix_photo_timezone(file_path, target_timezone, keep_backup, verbose)
                if success:
                    fixed_count += 1
                pbar.set_postfix({"Fixed": fixed_count, "Skipped": total_count - fixed_count})
            else:
                # Just check and report in verbose mode
                if verbose:
                    metadata = get_image_metadata(file_path)
                    if metadata:
                        datetime_original = metadata.get('DateTimeOriginal', 'N/A')
                        file_mtime = datetime.fromtimestamp(
                            os.path.getmtime(file_path), 
                            pytz.timezone(target_timezone)
                        )
                        tqdm.write(f"{file_path}")
                        tqdm.write(f"  DateTimeOriginal: {datetime_original}")
                        tqdm.write(f"  File mtime: {file_mtime.isoformat()}")
            
            pbar.update(1)
    
    print("-" * 50)
    print(f"Processed {total_count} images")
    if not dry_run:
        print(f"Fixed {fixed_count} images")

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Fix photo timezone issues")
    parser.add_argument("directory", help="Directory to scan for photos")
    parser.add_argument("--direct", action="store_true", 
                       help="Treat directory as single year folder (not base with subfolders)")
    parser.add_argument("--timezone", default="US/Pacific", help="Target timezone (default: US/Pacific)")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without fixing files")
    parser.add_argument("--replace", action="store_true", help="Fix photos directly in original folders (default: copy to {year}p folders)")
    parser.add_argument("--keep-backup", action="store_true", help="Keep backup files (.backup extension)")
    parser.add_argument("--verbose", action="store_true", help="Show detailed output for each photo processed")
    
    args = parser.parse_args()
    
    # Validate arguments
    if args.replace and args.dry_run:
        print("❌ Error: --replace cannot be used with --dry-run")
        exit(1)
    
    base_path = Path(args.directory)
    if not base_path.exists():
        print(f"Error: Directory {args.directory} does not exist")
        exit(1)
    
    print("📸 PHOTO TIMEZONE FIXING")
    print("========================")
    if args.dry_run:
        print("📋 DRY RUN MODE - No files will be modified")
    elif args.replace:
        print("⚠️  REPLACE MODE - Will modify original photos directly")
    else:
        print("📋 SAFE MODE - Will copy photos needing fixes to {year}p folders")
    print(f"📁 Processing: {base_path}")
    print(f"🌍 Target timezone: {args.timezone}")
    print()
    
    success_count = 0
    total_processed = 0
    
    if args.direct:
        # Process single year folder directly
        print(f"Processing single folder: {base_path.name}")
        if not args.dry_run and not args.replace:
            # Safe mode: copy photos needing fixes to {year}p folder
            parent_dir = base_path.parent
            folder_name = base_path.name
            photo_folder = parent_dir / f"{folder_name}p"
            
            copied_count = copy_photos_needing_fixes(base_path, photo_folder, args.timezone, args.verbose)
            if copied_count > 0:
                print(f"🔧 Fixing timezone metadata in {photo_folder}...")
                scan_and_fix_photos(photo_folder, args.timezone, dry_run=False, 
                                   keep_backup=args.keep_backup, verbose=args.verbose)
            else:
                print("✅ No photos needed timezone fixes")
        else:
            # Dry run or replace mode: process directly
            scan_and_fix_photos(base_path, args.timezone, dry_run=args.dry_run, 
                               keep_backup=args.keep_backup, verbose=args.verbose)
        success_count = 1
        total_processed = 1
    else:
        # Process all year subfolders (matching your video script pattern)
        year_folders = [item for item in base_path.iterdir() 
                       if item.is_dir() and item.name.isdigit() and len(item.name) == 4]
        
        if not year_folders:
            print("No year folders found. Use --direct for single folder processing.")
            return
        
        year_folders = sorted(year_folders)
        print(f"Found {len(year_folders)} year folders: {[f.name for f in year_folders]}")
        print()
        
        for year_folder in year_folders:
            print(f"📁 Processing {year_folder.name}...")
            try:
                if not args.dry_run and not args.replace:
                    # Safe mode: copy photos needing fixes to {year}p folder
                    photo_folder = base_path / f"{year_folder.name}p"
                    
                    copied_count = copy_photos_needing_fixes(year_folder, photo_folder, args.timezone, args.verbose)
                    if copied_count > 0:
                        print(f"🔧 Fixing timezone metadata in {photo_folder}...")
                        scan_and_fix_photos(photo_folder, args.timezone, dry_run=False, 
                                           keep_backup=args.keep_backup, verbose=args.verbose)
                    else:
                        print("✅ No photos needed timezone fixes")
                else:
                    # Dry run or replace mode: process directly
                    scan_and_fix_photos(year_folder, args.timezone, dry_run=args.dry_run, 
                                       keep_backup=args.keep_backup, verbose=args.verbose)
                success_count += 1
            except Exception as e:
                print(f"❌ Error processing {year_folder.name}: {e}")
            total_processed += 1
            print()
    
    print("🎯 PHOTO FIXING SUMMARY:")
    print("========================")
    print(f"✅ Successful: {success_count} folders")
    print(f"❌ Failed: {total_processed - success_count} folders")
    print(f"📁 Total processed: {total_processed} folders")
    
    # Show final state information
    if not args.dry_run:
        print()
        print("📁 FINAL STATE:")
        if args.replace:
            if args.direct:
                print(f"  Original folder: {base_path} (photos updated with proper timezone metadata)")
            else:
                print(f"  Original folders: {base_path}/{{year}}/ (photos updated with proper timezone metadata)")
        else:
            if args.direct:
                folder_name = base_path.name
                parent_dir = base_path.parent
                print(f"  Original folder: {base_path} (preserved)")
                print(f"  Fixed folder: {parent_dir}/{folder_name}p/ (photos with timezone corrections)")
            else:
                print(f"  Original folders: {base_path}/{{year}}/ (preserved)")
                print(f"  Fixed folders: {base_path}/{{year}}p/ (photos with timezone corrections)")
            
            print()
            print("🚀 NEXT STEPS:")
            print("1. Test upload a few {year}p photos to Immich to confirm correct timestamps")
            print("2. When satisfied with results, you can:")
            if args.direct:
                print(f"   - Replace originals: python fix_photo_timezones.py {base_path} --direct --replace")
            else:
                print(f"   - Replace originals: python fix_photo_timezones.py {base_path} --replace")
            print("   - Or manually copy fixed photos back to original folders")

if __name__ == "__main__":
    main()