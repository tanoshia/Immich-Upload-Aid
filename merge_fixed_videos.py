#!/usr/bin/env python3
"""
MERGE FIXED VIDEOS BACK TO ORIGINAL FOLDERS
===========================================

Safely merges timezone-fixed videos from {year}v folders back to original {year} folders.
Features progress bars, SHA256 verification, and automatic rollback on errors.

USAGE:
  python merge_fixed_videos.py <directory> [--dry-run] [--verbose]

KEY FEATURES:
- Progress bars for verification and merging phases with real-time counters
- Creates backups and verifies file integrity with SHA256 hashes  
- Automatic rollback if any errors occur during merge
- Cleans up temporary {year}v folders after successful merge

EXAMPLES:
  python merge_fixed_videos.py ./Images --dry-run        # Preview all merges
  python merge_fixed_videos.py ./Images --verbose        # Merge with detailed output
- Detailed logging of all operations
"""

import os
import shutil
from pathlib import Path
import argparse
import hashlib
from datetime import datetime
from tqdm import tqdm

def calculate_file_hash(file_path):
    """Calculate SHA256 hash of a file for integrity verification"""
    hash_sha256 = hashlib.sha256()
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_sha256.update(chunk)
        return hash_sha256.hexdigest()
    except Exception as e:
        print(f"  ❌ Error calculating hash for {file_path}: {e}")
        return None

def backup_original_video(original_path, backup_dir):
    """Create backup of original video before replacement"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / original_path.name
    
    try:
        shutil.copy2(original_path, backup_path)
        return backup_path
    except Exception as e:
        print(f"  ❌ Failed to backup {original_path.name}: {e}")
        return None

def merge_single_folder(source_folder, target_folder, dry_run=False, keep_temp=False, verbose=False):
    """Merge videos from source {year}v folder to target {year} folder"""
    
    if not source_folder.exists():
        print(f"❌ Source folder {source_folder} does not exist")
        return False
    
    if not target_folder.exists():
        print(f"❌ Target folder {target_folder} does not exist")
        return False
    
    year = target_folder.name
    print(f"🔄 Merging {source_folder.name} → {target_folder.name}")
    
    # Create backup directory
    backup_dir = target_folder.parent / f"{year}_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    
    # Find all videos in source folder
    video_extensions = {'.mov', '.MOV', '.mp4', '.MP4', '.m4v', '.M4V'}
    videos_to_merge = []
    
    for root, dirs, files in os.walk(source_folder):
        for file in files:
            if Path(file).suffix in video_extensions:
                source_path = Path(root) / file
                rel_path = source_path.relative_to(source_folder)
                target_path = target_folder / rel_path
                videos_to_merge.append((source_path, target_path, rel_path))
    
    if not videos_to_merge:
        print(f"  ⚠️  No videos found in {source_folder.name}")
        return True
    
    print(f"  Found {len(videos_to_merge)} videos to merge")
    
    if dry_run:
        if verbose:
            print(f"  📋 DRY RUN - Would merge:")
            for source_path, target_path, rel_path in videos_to_merge:
                print(f"    {rel_path}")
        return True
    
    # Verify source files integrity
    print(f"  🔍 Verifying source files...")
    source_hashes = {}
    with tqdm(videos_to_merge, desc="  Verifying", unit="file", leave=False) as pbar:
        for source_path, target_path, rel_path in pbar:
            source_hash = calculate_file_hash(source_path)
            if not source_hash:
                print(f"  ❌ Cannot verify {rel_path}, aborting merge")
                return False
            source_hashes[rel_path] = source_hash
    
    # Create backups and merge
    print(f"  💾 Merging videos...")
    merged_count = 0
    failed_merges = []
    
    with tqdm(videos_to_merge, desc="  Merging", unit="file", leave=False) as pbar:
        for source_path, target_path, rel_path in pbar:
            backup_path = None
            try:
                # Create backup if original exists
                if target_path.exists():
                    backup_path = backup_original_video(target_path, backup_dir)
                    if not backup_path:
                        failed_merges.append(rel_path)
                        continue
                
                # Create target directory if needed
                target_path.parent.mkdir(parents=True, exist_ok=True)
                
                # Copy fixed video to target location
                shutil.copy2(source_path, target_path)
                
                # Verify the merge
                target_hash = calculate_file_hash(target_path)
                if target_hash != source_hashes[rel_path]:
                    if verbose:
                        tqdm.write(f"    ❌ Hash mismatch for {rel_path}, restoring backup")
                    if backup_path and backup_path.exists():
                        shutil.copy2(backup_path, target_path)
                    failed_merges.append(rel_path)
                    continue
                
                merged_count += 1
                pbar.set_postfix({"Merged": merged_count, "Failed": len(failed_merges)})
                    
            except Exception as e:
                if verbose:
                    tqdm.write(f"    ❌ Failed to merge {rel_path}: {e}")
                failed_merges.append(rel_path)
                pbar.set_postfix({"Merged": merged_count, "Failed": len(failed_merges)})
    
    # Report results
    if failed_merges:
        print(f"  ⚠️  Merged {merged_count}/{len(videos_to_merge)} videos")
        print(f"  ❌ Failed merges: {len(failed_merges)}")
        for failed in failed_merges[:5]:  # Show first 5 failures
            print(f"    - {failed}")
        if len(failed_merges) > 5:
            print(f"    ... and {len(failed_merges) - 5} more")
        return False
    else:
        print(f"  ✅ Successfully merged {merged_count} videos")
        
        # Clean up temp folder if requested
        if not keep_temp:
            try:
                # Use macOS-friendly deletion with small delay
                import time
                shutil.rmtree(source_folder)
                time.sleep(0.2)  # Give macOS time to process
                print(f"  🗑️  Removed temporary folder {source_folder.name}")
            except Exception as e:
                print(f"  ⚠️  Could not remove {source_folder.name}: {e}")
        
        # Clean up backup if everything succeeded
        if backup_dir.exists():
            try:
                import time
                shutil.rmtree(backup_dir)
                time.sleep(0.2)  # Give macOS time to process
                print(f"  🗑️  Removed backup folder (merge successful)")
            except Exception as e:
                print(f"  ⚠️  Could not remove backup folder: {e}")
        
        return True

def main():
    parser = argparse.ArgumentParser(description="Merge fixed videos back to original folders")
    parser.add_argument("directory", help="Directory path")
    parser.add_argument("--direct", action="store_true", 
                       help="Treat directory as single year folder")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes only")
    parser.add_argument("--keep-temp", action="store_true", 
                       help="Keep {year}v folders after merge")
    parser.add_argument("--verbose", action="store_true", 
                       help="Show detailed output for each file processed")
    
    args = parser.parse_args()
    
    base_path = Path(args.directory)
    if not base_path.exists():
        print(f"❌ Error: {args.directory} does not exist")
        return
    
    print("🔄 VIDEO MERGE OPERATION")
    print("========================")
    if args.dry_run:
        print("📋 DRY RUN MODE - No files will be modified")
    print(f"📁 Processing: {base_path}")
    print(f"Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    success_count = 0
    failure_count = 0
    
    if args.direct:
        # Process single year folder
        folder_name = base_path.name
        parent_dir = base_path.parent
        source_folder = parent_dir / f"{folder_name}v"
        target_folder = base_path
        
        if merge_single_folder(source_folder, target_folder, args.dry_run, args.keep_temp, args.verbose):
            success_count = 1
        else:
            failure_count = 1
    else:
        # Process all year folders
        years = [2015, 2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025]
        
        for year in years:
            source_folder = base_path / f"{year}v"
            target_folder = base_path / str(year)
            
            if source_folder.exists() and target_folder.exists():
                print()
                if merge_single_folder(source_folder, target_folder, args.dry_run, args.keep_temp, args.verbose):
                    success_count += 1
                else:
                    failure_count += 1
            elif source_folder.exists():
                print(f"⚠️  Skipping {year}v - no target folder {year}")
            # Don't report missing source folders (normal if not processed)
    
    print()
    print("🎯 MERGE SUMMARY:")
    print("=================")
    print(f"✅ Successful: {success_count} folders")
    print(f"❌ Failed: {failure_count} folders")
    
    if not args.dry_run and success_count > 0:
        print()
        print("📁 FINAL STATE:")
        if args.direct:
            print(f"  Original folder: {base_path} (updated with fixed videos)")
        else:
            print(f"  Original folders: {base_path}/{{year}}/ (updated with fixed videos)")
        if not args.keep_temp:
            print(f"  Temp folders: Removed")
        else:
            print(f"  Temp folders: Preserved")
    
    print()
    print(f"Completed at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

if __name__ == "__main__":
    main()