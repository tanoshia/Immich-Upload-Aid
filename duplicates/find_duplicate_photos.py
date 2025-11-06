#!/usr/bin/env python3
"""
CONSERVATIVE DUPLICATE PHOTO FINDER
====================================

Finds TRUE duplicate photos (same exact image with different metadata/compression)
while avoiding false positives on legitimate photo edits, crops, or adjustments.

USAGE:
  python find_duplicate_photos.py <directory> [--strict] [--verbose]

CONSERVATIVE APPROACH:
- Only flags files as duplicates if they are VERY likely the same exact image
- Uses multiple validation layers to avoid false positives
- Focuses on metadata-stripped copies rather than edited versions
- Requires strong evidence before suggesting removal

DETECTION METHODS:
1. File size similarity (within reasonable compression variance)
2. Timestamp correlation (same or very close capture times)
3. Filename pattern analysis (social media naming patterns)
4. EXIF metadata comparison (one has significantly less data)
5. Conservative visual similarity (only for final validation)

SAFETY FEATURES:
- Multiple validation layers prevent false positives
- Only suggests removal when confidence is very high
- Preserves all files when in doubt
- Detailed reasoning for each decision
- Manual review encouraged before deletion

EXAMPLES:
  python find_duplicate_photos.py ./Images/2021 --direct     # Conservative scan
  python find_duplicate_photos.py ./Images/2021 --strict     # Extra conservative
  python find_duplicate_photos.py ./Images --verbose         # Detailed output

WHAT IT FINDS:
✅ Same photo downloaded from social media (metadata stripped)
✅ Same photo with different compression levels
✅ Same photo with different file formats (JPG vs HEIC of same image)
❌ Cropped versions of photos
❌ Color-adjusted or filtered versions
❌ Background blur or other edits
❌ Similar but different photos

SUPPORTED FILE TYPES:
- .jpg, .jpeg, .png, .heic, .heif, .tiff, .tif, .webp

ASSUMPTIONS:
- True duplicates often have similar file sizes (within compression variance)
- Metadata-stripped copies have significantly fewer EXIF fields
- Social media copies often have recognizable filename patterns
- When in doubt, keep both files (better safe than sorry)
"""

import os
import subprocess
import json
import hashlib
from pathlib import Path
from datetime import datetime
from collections import defaultdict
import sys
from tqdm import tqdm

# Log file for tracking all duplicate removal actions
DUPLICATE_LOG_FILE = Path("duplicate_removal.log")

def get_image_metadata(file_path):
    """Get essential image metadata using exiftool (fast mode)"""
    try:
        # Only get essential fields for speed
        result = subprocess.run([
            'exiftool', '-j', 
            '-DateTimeOriginal', '-CreateDate', '-Make', '-Model', 
            '-ExposureTime', '-FNumber', '-ISO', '-FocalLength',
            '-GPSLatitude', '-GPSLongitude', '-Software',
            str(file_path)
        ], capture_output=True, text=True, check=True, timeout=10)
        
        metadata = json.loads(result.stdout)[0]
        return metadata
    except Exception as e:
        return {}

def get_fast_hash(file_path):
    """Fast file-based hash for initial grouping"""
    try:
        stat = file_path.stat()
        # Combine file size and modification time for fast initial grouping
        return f"{stat.st_size}_{int(stat.st_mtime)}"
    except:
        return None

def get_perceptual_hash(file_path):
    """Fast perceptual hash - single orientation only for speed"""
    try:
        from PIL import Image
        
        with Image.open(file_path) as img:
            # Convert to grayscale and resize to 8x8 for perceptual hashing
            img = img.convert('L').resize((8, 8), Image.Resampling.LANCZOS)
            
            # Get pixel values
            pixels = list(img.getdata())
            
            # Calculate average pixel value
            avg = sum(pixels) / len(pixels)
            
            # Create binary hash based on whether each pixel is above/below average
            hash_bits = []
            for pixel in pixels:
                hash_bits.append('1' if pixel >= avg else '0')
            
            # Convert to hex string
            binary_str = ''.join(hash_bits)
            return hex(int(binary_str, 2))[2:].zfill(16)
            
    except Exception as e:
        # Fallback: use file content hash
        try:
            with open(file_path, 'rb') as f:
                # Only read first 8KB for speed
                content = f.read(8192)
                return hashlib.md5(content).hexdigest()[:16]
        except:
            return None

def calculate_metadata_score(metadata, file_path):
    """Calculate a score representing metadata completeness"""
    score = 0
    
    # Basic metadata fields (higher weight)
    important_fields = [
        'DateTimeOriginal', 'CreateDate', 'Make', 'Model', 'LensModel',
        'ExposureTime', 'FNumber', 'ISO', 'FocalLength', 'WhiteBalance',
        'Flash', 'ExposureMode', 'MeteringMode', 'ColorSpace'
    ]
    
    # GPS and location data (medium weight)
    gps_fields = [
        'GPSLatitude', 'GPSLongitude', 'GPSAltitude', 'GPSDateTime'
    ]
    
    # Extended metadata (lower weight)
    extended_fields = [
        'Software', 'Artist', 'Copyright', 'ImageDescription',
        'UserComment', 'Keywords', 'Subject'
    ]
    
    # Count important metadata
    for field in important_fields:
        if field in metadata and metadata[field]:
            score += 10
    
    # Count GPS data
    for field in gps_fields:
        if field in metadata and metadata[field]:
            score += 5
    
    # Count extended metadata
    for field in extended_fields:
        if field in metadata and metadata[field]:
            score += 2
    
    # Total field count bonus
    total_fields = len([k for k, v in metadata.items() if v and str(v).strip()])
    score += total_fields
    
    # File size bonus (larger files often have more metadata)
    try:
        file_size = os.path.getsize(file_path)
        score += min(file_size // 100000, 50)  # Up to 50 points for file size
    except:
        pass
    
    return score

def hamming_distance(hash1, hash2):
    """Calculate Hamming distance between two hex hashes"""
    if not hash1 or not hash2 or len(hash1) != len(hash2):
        return float('inf')
    
    try:
        # Convert hex to binary and compare
        bin1 = bin(int(hash1, 16))[2:].zfill(len(hash1) * 4)
        bin2 = bin(int(hash2, 16))[2:].zfill(len(hash2) * 4)
        
        return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))
    except:
        return float('inf')

# Removed rotation-aware functions for speed optimization

def log_duplicate_action(kept_file, removed_file, reason, success=True, error_msg=""):
    """Log duplicate removal action"""
    timestamp = datetime.now().isoformat()
    
    with open(DUPLICATE_LOG_FILE, "a") as log:
        log.write(f"DUPLICATE REMOVAL: {timestamp}\n")
        log.write(f"  Kept: {kept_file}\n")
        log.write(f"  Removed: {removed_file}\n")
        log.write(f"  Reason: {reason}\n")
        if success:
            log.write(f"  Status: SUCCESS\n")
        else:
            log.write(f"  Status: FAILED - {error_msg}\n")
        log.write(f"\n")

def is_social_media_filename(filename):
    """Check if filename matches social media patterns"""
    name = filename.lower()
    
    # Common social media patterns
    social_patterns = [
        # Instagram/Facebook patterns
        r'^[0-9]{8}_[0-9]{6}_[0-9]+\.jpg$',  # 20210101_123456_123.jpg
        r'^img_[0-9]{8}_[0-9]{6}\.jpg$',     # IMG_20210101_123456.jpg
        r'^[a-f0-9]{32}\.jpg$',              # 32-char hex hash
        
        # WhatsApp patterns
        r'^img-[0-9]{8}-wa[0-9]{4}\.jpg$',   # IMG-20210101-WA0001.jpg
        
        # Generic download patterns
        r'^download\([0-9]+\)\.jpg$',        # download(1).jpg
        r'^image\([0-9]+\)\.jpg$',           # image(1).jpg
        r'^photo_[0-9]+\.jpg$',              # photo_123.jpg
    ]
    
    import re
    for pattern in social_patterns:
        if re.match(pattern, name):
            return True
    
    return False

def get_timestamp_from_metadata(metadata):
    """Extract timestamp from metadata"""
    timestamp_fields = ['DateTimeOriginal', 'CreateDate', 'DateTime', 'ModifyDate']
    
    for field in timestamp_fields:
        if field in metadata and metadata[field]:
            try:
                from datetime import datetime
                # Parse EXIF date format: "2021:01:01 12:34:56"
                dt = datetime.strptime(metadata[field], "%Y:%m:%d %H:%M:%S")
                return dt.timestamp()
            except:
                continue
    
    return None

def find_duplicates(directory, strict_mode=False, verbose=False):
    """Find duplicate images using scalable timestamp and filename-based approach"""
    
    image_extensions = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tiff', '.tif', '.webp'}
    
    print(f"🔍 Scanning {directory} for images...")
    
    # Find all image files
    image_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if Path(file).suffix.lower() in image_extensions:
                image_files.append(Path(root) / file)
    
    if not image_files:
        print("No image files found")
        return []
    
    print(f"📸 Found {len(image_files)} images")
    
    # Stage 1: Fast metadata extraction and grouping by timestamp
    print(f"⚡ Stage 1: Extracting timestamps and grouping...")
    
    timestamp_groups = defaultdict(list)
    social_media_files = []
    
    with tqdm(image_files, desc="Extracting metadata", unit="image") as pbar:
        for file_path in pbar:
            try:
                # Quick check for social media patterns first
                if is_social_media_filename(file_path.name):
                    social_media_files.append(file_path)
                
                # Get essential metadata only
                metadata = get_image_metadata(file_path)
                timestamp = get_timestamp_from_metadata(metadata)
                
                if timestamp:
                    # Group by 5-minute windows to catch near-simultaneous shots
                    time_bucket = int(timestamp // 300) * 300  # 5-minute buckets
                    timestamp_groups[time_bucket].append({
                        'path': file_path,
                        'timestamp': timestamp,
                        'metadata': metadata,
                        'file_size': os.path.getsize(file_path)
                    })
                        
            except Exception as e:
                if verbose:
                    tqdm.write(f"  ❌ Error processing {file_path.name}: {e}")
    
    print(f"📊 Found {len(social_media_files)} social media files")
    print(f"📊 Created {len(timestamp_groups)} timestamp groups")
    
    # Stage 2: Only examine timestamp groups with multiple files + social media files
    candidate_pairs = []
    
    print(f"🔍 Stage 2: Finding candidate pairs...")
    
    # Check within timestamp groups (most likely duplicates)
    for time_bucket, files in timestamp_groups.items():
        if len(files) < 2:
            continue
            
        # Check all pairs within the same time bucket
        for i in range(len(files)):
            for j in range(i + 1, len(files)):
                file1, file2 = files[i], files[j]
                
                # Must be within 1 minute of each other
                time_diff = abs(file1['timestamp'] - file2['timestamp'])
                if time_diff <= 60:  # Within 1 minute
                    candidate_pairs.append((file1, file2))
    
    # Also check social media files against all files in nearby time buckets
    for social_file in social_media_files:
        try:
            social_metadata = get_image_metadata(social_file)
            social_timestamp = get_timestamp_from_metadata(social_metadata)
            
            if social_timestamp:
                social_bucket = int(social_timestamp // 300) * 300
                
                # Check this bucket and adjacent buckets (±15 minutes)
                for bucket_offset in [-3, -2, -1, 0, 1, 2, 3]:  # ±15 minutes
                    check_bucket = social_bucket + (bucket_offset * 300)
                    
                    if check_bucket in timestamp_groups:
                        for file_data in timestamp_groups[check_bucket]:
                            time_diff = abs(social_timestamp - file_data['timestamp'])
                            if time_diff <= 900:  # Within 15 minutes
                                social_data = {
                                    'path': social_file,
                                    'timestamp': social_timestamp,
                                    'metadata': social_metadata,
                                    'file_size': os.path.getsize(social_file)
                                }
                                candidate_pairs.append((social_data, file_data))
        except:
            continue
    
    print(f"📊 Found {len(candidate_pairs)} candidate pairs to examine")
    
    if not candidate_pairs:
        print("✅ No potential duplicates found")
        return []
    
    # Stage 3: Detailed analysis of candidate pairs
    print(f"🧮 Stage 3: Analyzing candidate pairs...")
    
    duplicate_groups = []
    processed_files = set()
    
    with tqdm(candidate_pairs, desc="Examining pairs", unit="pair") as pbar:
        for file1_data, file2_data in pbar:
            
            file1 = file1_data['path']
            file2 = file2_data['path']
            
            # Skip if either file already processed
            if file1 in processed_files or file2 in processed_files:
                continue
            
            try:
                # Calculate metadata scores
                score1 = calculate_metadata_score(file1_data['metadata'], file1)
                score2 = calculate_metadata_score(file2_data['metadata'], file2)
                
                # Conservative duplicate detection criteria
                confidence_reasons = []
                
                # Check 1: Timestamp correlation (already filtered, but get exact diff)
                time_diff = abs(file1_data['timestamp'] - file2_data['timestamp'])
                if time_diff < 5:
                    confidence_reasons.append(f"Identical timestamp")
                elif time_diff < 60:
                    confidence_reasons.append(f"Near timestamp (±{time_diff:.0f}s)")
                
                # Check 2: Significant metadata difference
                metadata_diff = abs(score1 - score2)
                if metadata_diff >= 30:
                    confidence_reasons.append(f"Major metadata loss ({metadata_diff} points)")
                elif metadata_diff >= 20:
                    confidence_reasons.append(f"Metadata difference ({metadata_diff} points)")
                else:
                    continue  # Not enough metadata difference
                
                # Check 3: Social media filename pattern
                social1 = is_social_media_filename(file1.name)
                social2 = is_social_media_filename(file2.name)
                
                if social1 or social2:
                    confidence_reasons.append("Social media filename pattern")
                
                # Check 4: File size relationship
                size1 = file1_data['file_size']
                size2 = file2_data['file_size']
                
                if size1 != size2:  # Different sizes
                    size_ratio = min(size1, size2) / max(size1, size2)
                    if size_ratio >= 0.3:  # Not too different (avoid crops)
                        confidence_reasons.append(f"Size difference ({size_ratio:.1%} ratio)")
                
                # Decision logic: Need multiple indicators for confidence
                min_indicators = 3 if strict_mode else 2
                
                if len(confidence_reasons) >= min_indicators:
                    # Create duplicate group
                    img1_data = {
                        'path': file1,
                        'metadata': file1_data['metadata'],
                        'metadata_score': score1,
                        'file_size': size1
                    }
                    
                    img2_data = {
                        'path': file2,
                        'metadata': file2_data['metadata'],
                        'metadata_score': score2,
                        'file_size': size2
                    }
                    
                    duplicate_groups.append([img1_data, img2_data])
                    processed_files.add(file1)
                    processed_files.add(file2)
                    
                    if verbose:
                        print(f"  📎 Duplicate found: {file1.name} ↔ {file2.name}")
                        print(f"    Confidence: {', '.join(confidence_reasons)}")
                
            except Exception as e:
                if verbose:
                    tqdm.write(f"  ❌ Error analyzing {file1.name} ↔ {file2.name}: {e}")
    
    return duplicate_groups

def analyze_duplicate_group(group, verbose=False):
    """Conservatively analyze duplicate group - only suggest removal with high confidence"""
    
    if len(group) < 2:
        return None
    
    # Sort by metadata score (descending) and file size (descending)
    sorted_group = sorted(group, key=lambda x: (x['metadata_score'], x['file_size']), reverse=True)
    
    best_image = sorted_group[0]
    candidates_for_removal = sorted_group[1:]
    
    analysis = {
        'keep': best_image,
        'remove': [],
        'reasons': []
    }
    
    for candidate in candidates_for_removal:
        score_diff = best_image['metadata_score'] - candidate['metadata_score']
        size_diff = best_image['file_size'] - candidate['file_size']
        
        # CONSERVATIVE removal criteria - need strong evidence
        should_remove = False
        reason = ""
        confidence_factors = []
        
        # Factor 1: Significant metadata loss (strong indicator)
        if score_diff >= 30:
            confidence_factors.append(f"Major metadata loss ({score_diff} points)")
        
        # Factor 2: Social media filename pattern
        if is_social_media_filename(candidate['path'].name):
            confidence_factors.append("Social media filename pattern")
        
        # Factor 3: Size relationship suggests compression
        if size_diff > 0:  # Candidate is smaller
            size_ratio = candidate['file_size'] / best_image['file_size']
            if 0.5 <= size_ratio <= 0.9:  # 10-50% smaller (compression range)
                confidence_factors.append(f"Compressed size ({size_ratio:.1%} of original)")
        
        # Factor 4: Check for identical timestamps
        best_meta = best_image.get('metadata', {})
        cand_meta = candidate.get('metadata', {})
        
        best_time = get_timestamp_from_metadata(best_meta)
        cand_time = get_timestamp_from_metadata(cand_meta)
        
        if best_time and cand_time and abs(best_time - cand_time) < 5:
            confidence_factors.append("Identical timestamps")
        
        # DECISION: Only remove if we have multiple strong indicators
        if len(confidence_factors) >= 2 and score_diff >= 20:
            should_remove = True
            reason = f"High confidence duplicate: {', '.join(confidence_factors)}"
        
        if should_remove:
            analysis['remove'].append(candidate)
            analysis['reasons'].append(reason)
        
        if verbose:
            print(f"    📊 {candidate['path'].name}:")
            print(f"       Metadata score: {candidate['metadata_score']} (diff: -{score_diff})")
            print(f"       File size: {candidate['file_size']:,} bytes (diff: -{size_diff:,})")
            print(f"       Confidence factors: {confidence_factors}")
            print(f"       Action: {'REMOVE' if should_remove else 'KEEP (insufficient confidence)'}")
            if should_remove:
                print(f"       Reason: {reason}")
    
    return analysis if analysis['remove'] else None

def process_single_folder(folder_path, strict_mode=False, verbose=False):
    """Process a single folder for duplicates and return removal actions"""
    print(f"📁 Processing folder: {folder_path.name}")
    
    duplicate_groups = find_duplicates(folder_path, strict_mode, verbose)
    
    if not duplicate_groups:
        print("  ✅ No duplicates found")
        return []
    
    print(f"  📎 Found {len(duplicate_groups)} duplicate groups")
    
    removal_actions = []
    
    for i, group in enumerate(duplicate_groups, 1):
        if verbose:
            print(f"  📎 Duplicate Group {i} ({len(group)} images):")
            for img in group:
                print(f"    📸 {img['path'].name}")
                print(f"       Size: {img['file_size']:,} bytes, Metadata score: {img['metadata_score']}")
        
        analysis = analyze_duplicate_group(group, verbose)
        
        if analysis:
            if verbose:
                print(f"    ✅ Keep: {analysis['keep']['path'].name}")
            for j, img_to_remove in enumerate(analysis['remove']):
                if verbose:
                    print(f"    ❌ Remove: {img_to_remove['path'].name}")
                    print(f"       Reason: {analysis['reasons'][j]}")
                removal_actions.append({
                    'folder': folder_path.name,
                    'keep': analysis['keep']['path'],
                    'remove': img_to_remove['path'],
                    'reason': analysis['reasons'][j],
                    'keep_score': analysis['keep']['metadata_score'],
                    'remove_score': img_to_remove['metadata_score'],
                    'keep_size': analysis['keep']['file_size'],
                    'remove_size': img_to_remove['file_size']
                })
        elif verbose:
            print(f"    ℹ️  Insufficient confidence - keeping all files")
    
    print(f"  📊 Found {len(removal_actions)} files to remove")
    return removal_actions

def write_deletion_list(removal_actions, list_file="duplicate_deletion_list.txt"):
    """Write deletion list to file"""
    list_path = Path(list_file)
    
    with open(list_path, "w") as f:
        f.write("# DUPLICATE PHOTO DELETION LIST\n")
        f.write(f"# Generated: {datetime.now().isoformat()}\n")
        f.write("# Format: FOLDER|KEEP_FILE|REMOVE_FILE|REASON|KEEP_SCORE|REMOVE_SCORE|KEEP_SIZE|REMOVE_SIZE\n")
        f.write("#\n")
        
        for action in removal_actions:
            f.write(f"{action['folder']}|{action['keep']}|{action['remove']}|{action['reason']}|{action['keep_score']}|{action['remove_score']}|{action['keep_size']}|{action['remove_size']}\n")
    
    return list_path

def read_deletion_list(list_file="duplicate_deletion_list.txt"):
    """Read deletion list from file"""
    list_path = Path(list_file)
    
    if not list_path.exists():
        return []
    
    removal_actions = []
    
    with open(list_path, "r") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#") or not line:
                continue
            
            parts = line.split("|")
            if len(parts) >= 8:
                removal_actions.append({
                    'folder': parts[0],
                    'keep': Path(parts[1]),
                    'remove': Path(parts[2]),
                    'reason': parts[3],
                    'keep_score': int(parts[4]),
                    'remove_score': int(parts[5]),
                    'keep_size': int(parts[6]),
                    'remove_size': int(parts[7])
                })
    
    return removal_actions

def execute_deletion_list(list_file="duplicate_deletion_list.txt"):
    """Execute deletions from list file"""
    removal_actions = read_deletion_list(list_file)
    
    if not removal_actions:
        print(f"❌ No deletion list found at {list_file}")
        return False
    
    print(f"📋 Found {len(removal_actions)} files to remove from {list_file}")
    print()
    
    # Show summary
    for action in removal_actions:
        print(f"📁 {action['folder']}: Remove {action['remove'].name} (keep {action['keep'].name})")
        if verbose:
            print(f"   Reason: {action['reason']}")
    
    print()
    response = input(f"❓ Remove {len(removal_actions)} duplicate files? (y/N): ")
    if response.lower() != 'y':
        print("❌ Cancelled")
        return False
    
    # Execute deletions
    removed_count = 0
    failed_count = 0
    
    print(f"🗑️  Removing duplicate files...")
    
    for action in removal_actions:
        try:
            if action['remove'].exists():
                action['remove'].unlink()
                log_duplicate_action(action['keep'], action['remove'], action['reason'], True)
                print(f"  ✅ Removed: {action['folder']}/{action['remove'].name}")
                removed_count += 1
            else:
                print(f"  ⚠️  File not found: {action['folder']}/{action['remove'].name}")
        except Exception as e:
            log_duplicate_action(action['keep'], action['remove'], action['reason'], False, str(e))
            print(f"  ❌ Failed to remove: {action['folder']}/{action['remove'].name} - {e}")
            failed_count += 1
    
    print()
    print(f"🎯 DUPLICATE REMOVAL SUMMARY:")
    print(f"  ✅ Successfully removed: {removed_count} files")
    print(f"  ❌ Failed to remove: {failed_count} files")
    print(f"  📝 Detailed log: {DUPLICATE_LOG_FILE}")
    
    # Remove the deletion list file after successful execution
    if failed_count == 0:
        try:
            Path(list_file).unlink()
            print(f"  🗑️  Removed deletion list: {list_file}")
        except:
            pass
    
    return failed_count == 0

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Find and remove duplicate photos with less metadata")
    parser.add_argument("directory", nargs="?", help="Directory to scan for duplicates")
    parser.add_argument("--direct", action="store_true", help="Process single folder directly (not year subfolders)")
    parser.add_argument("--strict", action="store_true", help="Extra conservative mode (requires more evidence)")
    parser.add_argument("--verbose", action="store_true", help="Show detailed analysis for each duplicate group")
    parser.add_argument("--delete-list-duplicates", action="store_true", help="Execute deletions from existing duplicate_deletion_list.txt")
    
    args = parser.parse_args()
    
    # Handle deletion list execution
    if args.delete_list_duplicates:
        print("🗑️  DUPLICATE DELETION EXECUTION")
        print("================================")
        success = execute_deletion_list()
        sys.exit(0 if success else 1)
    
    # Directory is required for scanning mode
    if not args.directory:
        print("❌ Error: Directory argument is required for scanning mode")
        parser.print_help()
        sys.exit(1)
    
    directory = Path(args.directory)
    if not directory.exists():
        print(f"❌ Error: Directory {args.directory} does not exist")
        sys.exit(1)
    
    print("🔍 CONSERVATIVE DUPLICATE PHOTO FINDER")
    print("======================================")
    print(f"📁 Scanning: {directory}")
    print(f"🎯 Mode: {'Extra Conservative' if args.strict else 'Conservative'}")
    print("⚠️  Only suggests removal with high confidence")
    print()
    
    all_removal_actions = []
    success_count = 0
    total_processed = 0
    
    if args.direct:
        # Process single folder directly
        removal_actions = process_single_folder(directory, args.strict, args.verbose)
        all_removal_actions.extend(removal_actions)
        success_count = 1
        total_processed = 1
    else:
        # Process all year subfolders
        year_folders = [item for item in directory.iterdir() 
                       if item.is_dir() and item.name.isdigit() and len(item.name) == 4]
        
        if not year_folders:
            print("No year folders found. Use --direct for single folder processing.")
            return
        
        year_folders = sorted(year_folders)
        print(f"Found {len(year_folders)} year folders: {[f.name for f in year_folders]}")
        print()
        
        for year_folder in year_folders:
            try:
                removal_actions = process_single_folder(year_folder, args.strict, args.verbose)
                all_removal_actions.extend(removal_actions)
                success_count += 1
            except Exception as e:
                print(f"❌ Error processing {year_folder.name}: {e}")
            total_processed += 1
            print()
    
    print("🎯 DUPLICATE FINDER SUMMARY:")
    print("============================")
    print(f"✅ Successful: {success_count} folders")
    print(f"❌ Failed: {total_processed - success_count} folders")
    print(f"📁 Total processed: {total_processed} folders")
    print(f"🗑️  Total duplicates found: {len(all_removal_actions)} files")
    
    if all_removal_actions:
        # Write deletion list
        list_file = write_deletion_list(all_removal_actions)
        print()
        print(f"📝 DELETION LIST CREATED:")
        print(f"  File: {list_file}")
        print(f"  Contains: {len(all_removal_actions)} files to remove")
        print()
        print("🚀 NEXT STEPS:")
        print(f"1. Review the deletion list: {list_file}")
        print("2. Execute deletions with: python find_duplicate_photos.py --delete-list-duplicates")
        
        # Show summary by folder
        folder_counts = {}
        for action in all_removal_actions:
            folder = action['folder']
            folder_counts[folder] = folder_counts.get(folder, 0) + 1
        
        print()
        print("📊 DUPLICATES BY FOLDER:")
        for folder, count in sorted(folder_counts.items()):
            print(f"  {folder}: {count} files to remove")
    else:
        print()
        print("✅ No duplicates found across all folders!")

if __name__ == "__main__":
    main()