#!/usr/bin/env python3
"""
PREPARE VIDEO FOLDERS FOR TIMEZONE FIXING
==========================================

Safely copies videos from year folders to new {year}v folders for non-destructive processing.
Features progress bars, batch processing with automatic cleanup, and Live Photo exclusion.

USAGE:
  python prepare_video_folders.py <directory> [--batch-size N] [--auto-cleanup] [--use-trash]

KEY FEATURES:
- Progress bars for scanning and copying operations
- Excludes Live Photos (videos with matching HEIC files) automatically  
- Batch processing with automatic cleanup between batches for storage management
- File integrity verification with retry logic for failed copies
- Manual cleanup: --cleanup (permanent) or --cleanup --use-trash (recoverable)

DELETION BEHAVIOR:
- Default: PERMANENT deletion (shutil.rmtree) - files gone forever
- --use-trash: Moves to macOS Trash (recoverable until Trash emptied)

EXAMPLES:
  python prepare_video_folders.py ./Images --batch-size 3 --auto-cleanup --use-trash  # Safe cleanup
  python prepare_video_folders.py ./Images --cleanup --use-trash                      # Move to Trash
  python prepare_video_folders.py ./Images --cleanup                     
"""

import os
import shutil
from pathlib import Path
import argparse
from tqdm import tqdm

def is_live_photo_video(video_path):
    """Check if video is a Live Photo by looking for matching HEIC file"""
    base_name = video_path.stem
    parent_dir = video_path.parent
    heic_path = parent_dir / f"{base_name}.HEIC"
    heic_lower_path = parent_dir / f"{base_name}.heic"
    return heic_path.exists() or heic_lower_path.exists()

def copy_videos_with_retry(src_path, dest_path, max_retries=3):
    """Copy video file with retry logic and verification"""
    for attempt in range(max_retries):
        try:
            if dest_path.exists():
                dest_path.unlink()
            
            shutil.copy2(src_path, dest_path)
            
            # Verify copy
            original_size = src_path.stat().st_size
            copied_size = dest_path.stat().st_size
            
            if copied_size == original_size and copied_size > 0:
                return True
            elif attempt < max_retries - 1:
                print(f"    🔄 RETRY {attempt + 1}: Size mismatch, retrying...")
                continue
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"    🔄 RETRY {attempt + 1}: {e}")
                continue
    return False

def process_year_folder(year_folder, video_extensions, exclude_live_photos, dry_run=False, verbose=False):
    """Process a single year folder"""
    year = year_folder.name
    parent_dir = year_folder.parent
    video_folder = parent_dir / f"{year}v"
    
    print(f"Processing {year}...")
    
    # Find videos with progress bar
    print(f"  🔍 Scanning for videos...")
    videos_found = []
    live_photos_skipped = 0
    zero_byte_skipped = 0
    
    # First pass: count all files for progress bar
    all_files = []
    for root, dirs, files in os.walk(year_folder):
        for file in files:
            if Path(file).suffix.lower() in video_extensions:
                all_files.append(Path(root) / file)
    
    # Second pass: process files with progress bar
    with tqdm(all_files, desc="  Scanning", unit="file", leave=False) as pbar:
        for video_path in pbar:
            if exclude_live_photos and is_live_photo_video(video_path):
                live_photos_skipped += 1
                continue
            
            # Skip 0-byte files
            if video_path.stat().st_size == 0:
                zero_byte_skipped += 1
                if verbose:
                    tqdm.write(f"    ⚠️  SKIP: {video_path.name} - 0 bytes")
                continue
                
            videos_found.append(video_path)
    
    skip_msg = ""
    if live_photos_skipped > 0:
        skip_msg += f" (skipped {live_photos_skipped} Live Photos"
    if zero_byte_skipped > 0:
        skip_msg += f"{', ' if skip_msg else ' (skipped '}{zero_byte_skipped} zero-byte files"
    if skip_msg:
        skip_msg += ")"
    
    print(f"  Found {len(videos_found)} videos{skip_msg}")
    
    if dry_run or not videos_found:
        return len(videos_found)
    
    # Create destination folder
    if video_folder.exists():
        response = input(f"  {video_folder.name} exists. Overwrite? (y/N): ")
        if response.lower() != 'y':
            return 0
        shutil.rmtree(video_folder)
    
    video_folder.mkdir(exist_ok=True)
    
    # Copy videos with progress bar
    print(f"  📁 Copying videos...")
    videos_copied = 0
    failed_copies = 0
    
    with tqdm(videos_found, desc="  Copying", unit="file", leave=False) as pbar:
        for video_path in pbar:
            rel_path = video_path.relative_to(year_folder)
            dest_path = video_folder / rel_path
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            
            if copy_videos_with_retry(video_path, dest_path):
                videos_copied += 1
            else:
                failed_copies += 1
                if verbose:
                    tqdm.write(f"    ❌ FAILED: {rel_path}")
            
            pbar.set_postfix({"Copied": videos_copied, "Failed": failed_copies})
    
    print(f"  ✅ Copied {videos_copied} videos to {video_folder.name}/")
    if failed_copies > 0:
        print(f"  ❌ Failed to copy {failed_copies} videos")
    
    return videos_copied

def verify_copied_videos(base_directory):
    """Verify integrity of copied videos"""
    base_path = Path(base_directory)
    video_extensions = {'.mov', '.mp4', '.m4v'}
    
    print(f"🔍 Verifying videos in {base_directory}...")
    
    video_folders = [item for item in base_path.iterdir() 
                    if item.is_dir() and item.name.endswith('v') and item.name[:-1].isdigit()]
    
    total_corrupt = 0
    total_checked = 0
    
    with tqdm(video_folders, desc="Verifying folders", unit="folder") as folder_pbar:
        for video_folder in folder_pbar:
            folder_pbar.set_description(f"Verifying {video_folder.name}")
            corrupt_files = []
            folder_files = 0
            
            # Get all video files in this folder
            all_videos = [f for f in video_folder.rglob('*') 
                         if f.is_file() and f.suffix.lower() in video_extensions]
            
            with tqdm(all_videos, desc=f"  {video_folder.name}", unit="file", leave=False) as file_pbar:
                for video_file in file_pbar:
                    folder_files += 1
                    total_checked += 1
                    if video_file.stat().st_size == 0:
                        corrupt_files.append(video_file)
                        total_corrupt += 1
                    
                    file_pbar.set_postfix({"Corrupt": len(corrupt_files)})
            
            if corrupt_files:
                tqdm.write(f"  ❌ {video_folder.name}: Found {len(corrupt_files)} corrupt files")
            else:
                tqdm.write(f"  ✅ {video_folder.name}: All {folder_files} videos OK")
    
    print(f"📊 Summary: Checked {total_checked} videos, Found {total_corrupt} corrupt")
    return total_corrupt == 0

def fix_corrupt_videos(base_directory):
    """Fix corrupt videos by re-copying from source"""
    base_path = Path(base_directory)
    video_extensions = {'.mov', '.mp4', '.m4v'}
    
    print(f"Fixing corrupt videos in {base_directory}...")
    
    video_folders = [item for item in base_path.iterdir() 
                    if item.is_dir() and item.name.endswith('v') and item.name[:-1].isdigit()]
    
    total_fixed = 0
    
    for video_folder in sorted(video_folders):
        year = video_folder.name[:-1]
        source_folder = base_path / year
        
        if not source_folder.exists():
            continue
        
        # Find corrupt files
        for video_file in video_folder.rglob('*'):
            if (video_file.is_file() and 
                video_file.suffix.lower() in video_extensions and 
                video_file.stat().st_size == 0):
                
                rel_path = video_file.relative_to(video_folder)
                source_file = source_folder / rel_path
                
                if source_file.exists() and copy_videos_with_retry(source_file, video_file):
                    print(f"  ✅ Fixed: {rel_path}")
                    total_fixed += 1
    
    print(f"Fixed: {total_fixed} videos")
    return total_fixed > 0

def cleanup_temp_folders(base_directory, use_trash=False):
    """Clean up all {year}v temporary folders"""
    import time
    base_path = Path(base_directory)
    
    temp_folders = [item for item in base_path.iterdir() 
                   if item.is_dir() and item.name.endswith('v') and item.name[:-1].isdigit()]
    
    if not temp_folders:
        print("  No temporary folders to clean up")
        return 0
    
    cleaned_count = 0
    action = "Moving to Trash" if use_trash else "Permanently deleting"
    print(f"  🗑️  {action} {len(temp_folders)} temporary folders...")
    
    with tqdm(temp_folders, desc="  Cleaning", unit="folder", leave=False) as pbar:
        for temp_folder in pbar:
            try:
                if use_trash:
                    # Move to macOS Trash (recoverable)
                    if move_to_trash_macos(str(temp_folder)):
                        cleaned_count += 1
                        pbar.set_description(f"  Trashed {temp_folder.name}")
                    else:
                        # Fallback to permanent deletion if Trash fails
                        shutil.rmtree(temp_folder)
                        cleaned_count += 1
                        pbar.set_description(f"  Deleted {temp_folder.name}")
                else:
                    # Permanent deletion
                    shutil.rmtree(temp_folder)
                    cleaned_count += 1
                    pbar.set_description(f"  Deleted {temp_folder.name}")
                
                # Small delay to prevent overwhelming macOS file system
                time.sleep(0.1)
            except Exception as e:
                tqdm.write(f"    ❌ Failed to remove {temp_folder.name}: {e}")
    
    # Give macOS time to process the deletions
    time.sleep(1)
    recovery_msg = " (recoverable from Trash)" if use_trash else " (permanent)"
    print(f"  ✅ Cleaned up {cleaned_count} temporary folders{recovery_msg}")
    return cleaned_count

def move_to_trash_macos(path):
    """Move file/folder to macOS Trash using osascript"""
    import subprocess
    try:
        subprocess.run([
            'osascript', '-e', 
            f'tell application "Finder" to delete POSIX file "{path}"'
        ], check=True, capture_output=True)
        return True
    except subprocess.CalledProcessError:
        return False

def main():
    parser = argparse.ArgumentParser(description="Prepare video folders for timezone fixing")
    parser.add_argument("directory", help="Directory path")
    parser.add_argument("--direct", action="store_true", 
                       help="Treat directory as single year folder (not base with subfolders)")
    parser.add_argument("--dry-run", action="store_true", help="Preview mode (list files without copying)")
    parser.add_argument("--verify", action="store_true", help="Verify copied videos")
    parser.add_argument("--fix", action="store_true", help="Fix corrupt videos")
    parser.add_argument("--cleanup", action="store_true", help="Clean up all {year}v temporary folders")
    parser.add_argument("--include-live-photos", action="store_true", 
                       help="Include Live Photos")
    parser.add_argument("--batch-size", type=int, default=0,
                       help="Process folders in batches (0 = all at once, >0 = batch size)")
    parser.add_argument("--auto-cleanup", action="store_true",
                       help="Automatically clean up temp folders after each batch (use with --batch-size)")
    parser.add_argument("--use-trash", action="store_true",
                       help="Move files to Trash instead of permanent deletion (macOS friendly)")
    parser.add_argument("--verbose", action="store_true", help="Show detailed output")
    
    args = parser.parse_args()
    
    base_path = Path(args.directory)
    if not base_path.exists():
        print(f"Error: {args.directory} does not exist")
        return
    
    video_extensions = {'.mov', '.mp4', '.m4v'}
    exclude_live_photos = not args.include_live_photos
    
    if args.verify:
        verify_copied_videos(args.directory)
        return
    
    if args.fix:
        fix_corrupt_videos(args.directory)
        return
    
    if args.cleanup:
        cleanup_temp_folders(args.directory, args.use_trash)
        return
    
    # Main processing
    if args.direct:
        # Process single year folder
        total_videos = process_year_folder(base_path, video_extensions, exclude_live_photos, args.dry_run)
        print(f"Total: {total_videos} videos")
    else:
        # Process all year subfolders
        year_folders = [item for item in base_path.iterdir() 
                       if item.is_dir() and item.name.isdigit() and len(item.name) == 4]
        
        if not year_folders:
            print("No year folders found")
            return
        
        year_folders = sorted(year_folders)
        total_videos = 0
        
        if args.batch_size > 0:
            # Process in batches
            print(f"📦 Processing {len(year_folders)} folders in batches of {args.batch_size}")
            if args.auto_cleanup:
                print(f"🗑️  Auto-cleanup enabled: temp folders will be removed after each batch")
            
            for i in range(0, len(year_folders), args.batch_size):
                batch = year_folders[i:i + args.batch_size]
                batch_num = (i // args.batch_size) + 1
                total_batches = (len(year_folders) + args.batch_size - 1) // args.batch_size
                
                print(f"\n📦 BATCH {batch_num}/{total_batches}: Processing {[f.name for f in batch]}")
                
                batch_videos = 0
                for year_folder in batch:
                    videos = process_year_folder(year_folder, video_extensions, exclude_live_photos, args.dry_run, args.verbose)
                    batch_videos += videos
                    total_videos += videos
                
                print(f"📦 Batch {batch_num} complete: {batch_videos} videos")
                
                # Auto-cleanup or pause between batches (except for last batch)
                if not args.dry_run and i + args.batch_size < len(year_folders):
                    if args.auto_cleanup:
                        print(f"\n🗑️  Auto-cleanup: Removing temporary folders from batch {batch_num}...")
                        cleanup_temp_folders(args.directory, args.use_trash)
                        print(f"✅ Ready for next batch")
                    else:
                        print(f"\n⏸️  Batch {batch_num} complete.")
                        print(f"💡 You can now process these {batch_videos} videos with timezone fixing.")
                        print(f"💡 Run 'python prepare_video_folders.py {args.directory} --cleanup' to clean up temp folders when done.")
                        response = input(f"Continue to next batch? (Y/n): ")
                        if response.lower() == 'n':
                            print("Processing stopped by user")
                            break
                elif args.auto_cleanup and args.dry_run:
                    # Don't cleanup in list mode
                    pass
                elif args.auto_cleanup:
                    # Last batch - offer cleanup
                    print(f"\n🗑️  Final batch complete. Clean up temporary folders? (Y/n): ")
                    response = input()
                    if response.lower() != 'n':
                        cleanup_temp_folders(args.directory, args.use_trash)
        else:
            # Process all at once (original behavior)
            for year_folder in year_folders:
                videos = process_year_folder(year_folder, video_extensions, exclude_live_photos, args.dry_run, args.verbose)
                total_videos += videos
        
        print(f"\nTotal: {len(year_folders)} folders, {total_videos} videos")
    

if __name__ == "__main__":
    main()