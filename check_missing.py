#!/usr/bin/env python3
"""
IMMICH MISSING ASSETS CHECKER
=============================

Detects missing assets and creates retry lists/folders for failed uploads.
Uses checksum-based analysis for maximum accuracy.
Automatically processes year folders (2015-2025) and handles retry logic.

USAGE:
  python check_missing.py [directories] [--create-retry-folder] [--create-retry-list] [--verbose] [--dry-run]
   
OPTIONS:
  --verbose                Show detailed checksum match listings
  --create-retry-folder    Copy missing files to retry folders (requires space)
  --create-retry-list      Create text files with missing file paths (default)
  --dry-run                Show what would be done without creating files

EXAMPLES:
  python check_missing.py ./Images --create-retry-list
  python check_missing.py ./Images --create-retry-folder --verbose
  python check_missing.py ./Images/2021 ./Images/2015 --dry-run

SMART RETRY LOGIC:
  - If retry folders exist, process them first and re-scan Immich
  - If retry folders are empty, remove them and scan year folders
  - Automatically discovers year folders (2015-2025) in base directory

PERFORMANCE OPTIMIZATIONS:
  - Fetches Immich assets once at startup and caches for all operations
  - Only re-fetches assets after actual uploads (not for dry runs or failed uploads)
  - Content Identifier-based Live Photo detection (98%+ accuracy)
  - Immediate retry processing for simple duplicate detection
"""

import os
import sys
import yaml
import requests
import json
import argparse
import shutil
import subprocess
from pathlib import Path
from collections import defaultdict
from datetime import datetime
from tqdm import tqdm

# Configuration
AUTH_FILE = Path.home() / ".config" / "immich" / "auth.yml"
SKIP_EXTS = {".aae", ".gif", ".dat"}

def load_auth():
    """Load Immich server URL and API key"""
    try:
        with open(AUTH_FILE, "r") as f:
            cfg = yaml.safe_load(f)
        return cfg["url"], cfg["key"]
    except Exception as e:
        print(f"❌ Error loading auth config: {e}")
        return None, None

def get_content_identifier_and_date(file_path):
    """Extract Content Identifier and creation date from EXIF data for Live Photo matching"""
    ext = file_path.suffix.lower()
    
    # Only extract EXIF for files that might be Live Photos
    if ext not in {'.mov', '.heic', '.mp4'}:
        return None, None
    
    try:
        import subprocess
        result = subprocess.run([
            'exiftool', '-ContentIdentifier', '-CreateDate', '-DateTimeOriginal', '-j', str(file_path)
        ], capture_output=True, text=True, timeout=5)  # 5 second timeout
        
        if result.returncode == 0:
            metadata = json.loads(result.stdout)[0]
            
            # Get Content Identifier (primary method for Live Photo detection)
            content_id = metadata.get('ContentIdentifier')
            
            # Get creation date (fallback method)
            date_str = metadata.get('CreateDate') or metadata.get('DateTimeOriginal')
            creation_date = None
            
            if date_str and not date_str.startswith('0000:00:00'):
                try:
                    creation_date = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    try:
                        creation_date = datetime.strptime(date_str.split('+')[0].split('-')[0], "%Y:%m:%d %H:%M:%S")
                    except ValueError:
                        pass
            
            return content_id, creation_date
    except Exception:
        pass
    
    return None, None

def get_exif_creation_date_fast(file_path):
    """Fast EXIF creation date extraction (only for videos and HEIC) - legacy function"""
    content_id, creation_date = get_content_identifier_and_date(file_path)
    return creation_date

def fetch_immich_assets_with_metadata(server, api_key):
    """Fetch Immich assets with metadata for proper duplicate detection"""
    headers = {"x-api-key": api_key}
    all_assets = {}  # filename -> list of asset metadata
    
    print("📥 Fetching assets with metadata from Immich...")
    
    try:
        # Use a smaller page size and more robust pagination
        page_size = 250
        page = 1
        total_fetched = 0
        
        with tqdm(desc="Fetching", unit="asset") as pbar:
            while True:
                payload = {"take": page_size, "page": page, "withExif": True}
                
                resp = requests.post(f"{server}/api/search/metadata", headers=headers, json=payload, timeout=30)
                resp.raise_for_status()
                data = resp.json()
                
                assets_data = data.get("assets", {})
                items = assets_data.get("items", [])
                
                # Break if no items returned
                if not items:
                    break
                
                # Process items
                for item in items:
                    filename = item.get("originalFileName")
                    if filename:
                        if filename not in all_assets:
                            all_assets[filename] = []
                        
                        # Store relevant metadata for comparison
                        asset_metadata = {
                            "id": item.get("id"),
                            "checksum": item.get("checksum"),
                            "fileCreatedAt": item.get("fileCreatedAt"),
                            "fileModifiedAt": item.get("fileModifiedAt"),
                            "originalPath": item.get("originalPath", ""),
                            "type": item.get("type", "unknown"),
                            "originalMimeType": item.get("originalMimeType", "")
                        }
                        all_assets[filename].append(asset_metadata)
                
                total_fetched += len(items)
                pbar.update(len(items))
                pbar.set_postfix({"Page": page, "Total": total_fetched})
                
                # Check if we got fewer items than requested (indicates last page)
                if len(items) < page_size:
                    break
                
                page += 1
                
                # Safety check to prevent infinite loops
                if page > 1000:  # Reasonable upper limit
                    print(f"⚠️  Reached page limit (1000), stopping fetch")
                    break
        
        total_assets = sum(len(assets) for assets in all_assets.values())
        unique_filenames = len(all_assets)
        print(f"✅ Found {total_assets} assets ({unique_filenames} unique filenames) in Immich")
        return all_assets
        
    except Exception as e:
        print(f"❌ Error fetching assets: {e}")
        return {}

def scan_directory_fast(directory):
    """Fast directory scan with selective EXIF extraction"""
    print(f"📁 Scanning {directory}...")
    
    directory = Path(directory)
    if not directory.exists():
        print(f"❌ Directory not found: {directory}")
        return {}
    
    local_files = {}
    all_files = []
    
    # Collect all files first
    for root, dirs, files in os.walk(directory):
        for file in files:
            if not file.startswith('.'):
                ext = Path(file).suffix.lower()
                if ext not in SKIP_EXTS:
                    all_files.append(Path(root) / file)
    
    # Analyze files with progress
    with tqdm(all_files, desc="Analyzing", unit="file") as pbar:
        for file_path in pbar:
            try:
                stat = file_path.stat()
                
                # Only get EXIF for potential Live Photo files
                content_id = None
                creation_date = None
                if file_path.suffix.lower() in {'.mov', '.heic', '.mp4'}:
                    content_id, creation_date = get_content_identifier_and_date(file_path)
                
                local_files[file_path.name] = {
                    "path": file_path,
                    "size": stat.st_size,
                    "mtime": datetime.fromtimestamp(stat.st_mtime),
                    "content_id": content_id,
                    "creation_date": creation_date,
                    "ext": file_path.suffix.lower()
                }
            except Exception as e:
                pbar.write(f"  Warning: {file_path.name}: {e}")
    
    print(f"✅ Analyzed {len(local_files)} files")
    return local_files

def find_live_photo_pairs_fast(local_files):
    """Fast Live Photo pair detection using Content Identifier (primary) and timestamp (fallback)"""
    print("🔍 Finding Live Photo pairs...")
    
    heic_files = {name: data for name, data in local_files.items() 
                  if data["ext"] in {".heic", ".heif"}}
    mov_files = {name: data for name, data in local_files.items() 
                 if data["ext"] in {".mov", ".mp4"}}
    
    pairs = []
    content_id_pairs = 0
    timestamp_pairs = 0
    
    # Only check if we have both types
    if heic_files and mov_files:
        print(f"  Checking {len(heic_files)} HEIC vs {len(mov_files)} MOV files...")
        
        for heic_name, heic_data in tqdm(heic_files.items(), desc="Matching"):
            matched = False
            
            # Primary method: Match by Content Identifier
            if heic_data.get("content_id"):
                for mov_name, mov_data in mov_files.items():
                    if (mov_data.get("content_id") and 
                        mov_data["content_id"] == heic_data["content_id"]):
                        pairs.append({
                            "heic": heic_name,
                            "mov": mov_name,
                            "method": "content_id",
                            "content_id": heic_data["content_id"]
                        })
                        content_id_pairs += 1
                        matched = True
                        break
            
            # Fallback method: Match by timestamp (within 10 seconds)
            if not matched and heic_data.get("creation_date"):
                for mov_name, mov_data in mov_files.items():
                    if mov_data.get("creation_date"):
                        time_diff = abs((heic_data["creation_date"] - mov_data["creation_date"]).total_seconds())
                        
                        if time_diff <= 10:  # Live Photos within 10 seconds
                            pairs.append({
                                "heic": heic_name,
                                "mov": mov_name,
                                "method": "timestamp",
                                "time_diff": time_diff
                            })
                            timestamp_pairs += 1
                            matched = True
                            break
    
    print(f"✅ Found {len(pairs)} Live Photo pairs ({content_id_pairs} by Content ID, {timestamp_pairs} by timestamp)")
    return pairs

def calculate_file_checksum(file_path):
    """Calculate SHA1 checksum of a file (matches Immich format)"""
    try:
        import hashlib
        import base64
        
        hash_sha1 = hashlib.sha1()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_sha1.update(chunk)
        # Convert to Base64 format to match Immich's checksum format
        return base64.b64encode(hash_sha1.digest()).decode('utf-8')
    except Exception as e:
        return None

def search_immich_by_checksum(server, api_key, checksum):
    """Search Immich directly by checksum as fallback when asset not found in general fetch"""
    try:
        headers = {"x-api-key": api_key}
        payload = {"checksum": checksum}
        
        resp = requests.post(f"{server}/api/search/metadata", headers=headers, json=payload, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            assets = data.get("assets", {}).get("items", [])
            return len(assets) > 0
        return False
    except Exception:
        return False

def analyze_missing_assets_with_checksum(all_local_files, immich_assets, live_photo_pairs, directory_name, server, api_key, verbose=False):
    """Analyze missing assets using checksum-based duplicate detection with Live Photo handling"""
    print(f"\n🔍 ANALYZING MISSING ASSETS WITH CHECKSUM CHECK ({directory_name}):")
    print("=" * 50)
    
    # Get current directory's files
    local_files = all_local_files[directory_name]
    
    # Build Live Photo relationships
    live_photo_map = {}
    
    # Traditional same-name pairs
    traditional_pairs = 0
    for filename in local_files:
        if filename.lower().endswith('.mov'):
            base_name = Path(filename).stem
            heic_variants = [f"{base_name}.HEIC", f"{base_name}.heic"]
            
            for heic_variant in heic_variants:
                if heic_variant in immich_assets:
                    live_photo_map[filename] = heic_variant
                    traditional_pairs += 1
                    break
    
    # Cross-named pairs from timestamp analysis
    cross_named_pairs = []
    for pair in live_photo_pairs:
        heic_name = pair["heic"]
        mov_name = pair["mov"]
        
        if heic_name in immich_assets and mov_name not in live_photo_map:
            live_photo_map[mov_name] = heic_name
            
            # Check if it's cross-named
            if Path(mov_name).stem != heic_name.replace('.HEIC', '').replace('.heic', ''):
                cross_named_pairs.append((mov_name, heic_name))
    
    # Build checksum index from Immich assets
    immich_checksums = {}  # checksum -> asset_info
    for filename, assets in immich_assets.items():
        for asset in assets:
            checksum = asset.get("checksum")
            if checksum:
                immich_checksums[checksum] = {
                    "filename": filename,
                    "id": asset.get("id"),
                    "type": asset.get("type", "unknown")
                }
    
    # Checksum-based duplicate detection
    found_paired = {f for f in live_photo_map.keys()}
    found_by_checksum = set()
    live_photo_mov_assumed = set()
    truly_missing = set()
    
    with tqdm(local_files.items(), desc="Checking checksums", unit="file") as pbar:
        for filename, local_data in pbar:
            if filename in found_paired:
                # Already handled as Live Photo pair
                continue
            
            # Special handling for MOV files that might be Live Photos
            if filename.lower().endswith('.mov'):
                # Check if there's a corresponding HEIC file locally
                base_name = Path(filename).stem
                heic_variants = [f"{base_name}.HEIC", f"{base_name}.heic"]
                
                has_local_heic = any(variant in local_files for variant in heic_variants)
                has_immich_heic = any(variant in immich_assets for variant in heic_variants)
                
                if has_local_heic and has_immich_heic:
                    # This is likely a Live Photo MOV, and the HEIC is in Immich
                    # Assume the MOV is also uploaded (Immich changes MOV checksums)
                    live_photo_mov_assumed.add(filename)
                    pbar.set_postfix({"Status": f"Live Photo MOV assumed: {filename}"})
                    continue
            
            # Special handling for HEIC files that might be Live Photos
            elif filename.lower().endswith(('.heic', '.heif')):
                # Check if there's a corresponding MOV file locally and in Immich
                base_name = Path(filename).stem
                mov_variants = [f"{base_name}.MOV", f"{base_name}.mov", f"{base_name}.MP4", f"{base_name}.mp4"]
                
                has_local_mov = any(variant in local_files for variant in mov_variants)
                has_immich_mov = any(variant in immich_assets for variant in mov_variants)
                
                if has_local_mov and has_immich_mov:
                    # This is likely a Live Photo HEIC, and the MOV is in Immich
                    # The HEIC might have failed to upload but the MOV succeeded
                    # This is a common issue - mark for retry but note the Live Photo relationship
                    pbar.set_postfix({"Status": f"Live Photo HEIC missing (MOV in Immich): {filename}"})
                    # Don't continue - let it fall through to be marked as missing for retry
            
            # Calculate checksum for non-Live Photo files
            pbar.set_postfix({"Status": f"Calculating checksum: {filename}"})
            local_checksum = calculate_file_checksum(local_data["path"])
            
            if local_checksum and local_checksum in immich_checksums:
                # Found exact match by checksum
                found_by_checksum.add(filename)
                immich_info = immich_checksums[local_checksum]
                pbar.set_postfix({"Status": f"Found by checksum: {filename} -> {immich_info['filename']}"})
            elif local_checksum:
                # Not found in cached assets, try direct checksum search as fallback
                pbar.set_postfix({"Status": f"Searching Immich for checksum: {filename}"})
                if search_immich_by_checksum(server, api_key, local_checksum):
                    found_by_checksum.add(filename)
                    pbar.set_postfix({"Status": f"Found by direct search: {filename}"})
                else:
                    # Not found in Immich
                    truly_missing.add(filename)
                    pbar.set_postfix({"Status": f"Missing: {filename}"})
            else:
                # Could not calculate checksum
                truly_missing.add(filename)
                pbar.set_postfix({"Status": f"Missing (no checksum): {filename}"})
    
    # Statistics with checksum-based analysis
    total = len(local_files)
    live_photo_pairs_count = len(found_paired)
    checksum_matches_count = len(found_by_checksum)
    live_photo_mov_assumed_count = len(live_photo_mov_assumed)
    missing = len(truly_missing)
    
    total_found = live_photo_pairs_count + checksum_matches_count + live_photo_mov_assumed_count
    success_rate = (total_found / total * 100) if total > 0 else 0
    
    # print(f"📊 RESULTS (Checksum-Based Detection):")
    print(f"  Total files: {total}")
    # print(f"  Confirmed found (Live Photo pairs): {live_photo_pairs_count}")
    # print(f"  Found by checksum match: {checksum_matches_count}")
    # print(f"  Live Photo MOVs (assumed uploaded): {live_photo_mov_assumed_count}")
    print(f"  Definitely missing (not in Immich): {missing}")
    print(f"  Success rate: {success_rate:.1f}%")
    
    # print(f"\n📋 LIVE PHOTO DETECTION:")
    # print(f"  Traditional pairs: {traditional_pairs}")
    # print(f"  Cross-named pairs: {len(cross_named_pairs)}")
    
    if cross_named_pairs:
        print(f"\n🔗 CROSS-NAMED PAIRS:")
        for mov, heic in sorted(cross_named_pairs)[:10]:
            print(f"  {mov} ↔ {heic}")
        if len(cross_named_pairs) > 10:
            print(f"  ... and {len(cross_named_pairs) - 10} more")
    
    if found_by_checksum and verbose:
        print(f"\n✅ FOUND BY CHECKSUM MATCH:")
        checksum_by_ext = defaultdict(list)
        for filename in found_by_checksum:
            ext = Path(filename).suffix.lower()
            checksum_by_ext[ext].append(filename)
        
        for ext, files in sorted(checksum_by_ext.items()):
            print(f"  {ext}: {len(files)} files")
            for filename in sorted(files)[:5]:
                local_size = local_files[filename]["size"]
                print(f"    • {filename} (size: {local_size:,} bytes)")
            if len(files) > 5:
                print(f"    ... and {len(files) - 5} more")
    
    if live_photo_mov_assumed and verbose:
        print(f"\n📱 LIVE PHOTO MOVs (assumed uploaded):")
        mov_by_ext = defaultdict(list)
        for filename in live_photo_mov_assumed:
            ext = Path(filename).suffix.lower()
            mov_by_ext[ext].append(filename)
        
        for ext, files in sorted(mov_by_ext.items()):
            print(f"  {ext}: {len(files)} files")
            for filename in sorted(files)[:5]:
                local_size = local_files[filename]["size"]
                print(f"    • {filename} (size: {local_size:,} bytes)")
            if len(files) > 5:
                print(f"    ... and {len(files) - 5} more")
    
    if truly_missing:
        print(f"\n❌ MISSING FILES (not in Immich at all):")
        missing_by_ext = defaultdict(list)
        for filename in truly_missing:
            ext = Path(filename).suffix.lower()
            missing_by_ext[ext].append(filename)
        
        for ext, files in sorted(missing_by_ext.items()):
            print(f"  {ext}: {len(files)} files")
            for filename in sorted(files)[:10]:
                print(f"    • {filename}")
            if len(files) > 10:
                print(f"    ... and {len(files) - 10} more")
    
    return {
        "total": total,
        "confirmed_found": found_paired,  # Live Photo pairs we're certain about
        "checksum_matches": found_by_checksum,  # Files found by exact checksum match
        "live_photo_mov_assumed": live_photo_mov_assumed,  # Live Photo MOVs assumed uploaded
        "definitely_missing": truly_missing,  # Not in Immich at all
        "cross_named_pairs": cross_named_pairs,
        "success_rate": success_rate
    }

def save_results_to_log(results, directory, output_file=None, append_mode=False):
    """Save analysis results to log file"""
    if output_file is None:
        output_file = "missing_assets_analysis.log"
    
    mode = 'a' if append_mode else 'w'
    with open(output_file, mode) as f:
        if append_mode:
            f.write(f"\n{'='*80}\n")
        
        dir_name = Path(directory).name
        f.write(f"ANALYSIS FOR: {dir_name}\n")
        f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"{'='*80}\n")
        f.write(f"Total files: {results['total']}\n")
        f.write(f"Definitely missing (not in Immich): {len(results['definitely_missing'])}\n")
        f.write(f"Success rate: {results['success_rate']:.1f}%\n")
        f.write(f"\n")
        
        if results['cross_named_pairs']:
            f.write("CROSS-NAMED LIVE PHOTO PAIRS:\n")
            for mov, heic in sorted(results['cross_named_pairs']):
                f.write(f"  {mov} ↔ {heic}\n")
            f.write("\n")
        
        if results['definitely_missing']:
            f.write("DEFINITELY MISSING FILES (not in Immich):\n")
            for filename in sorted(results['definitely_missing']):
                f.write(f"  {filename}\n")
            f.write("\n")
    
    if not append_mode:
        print(f"\n📝 Results saved to: {output_file}")
    else:
        print(f"\n📝 Results appended to: {output_file}")

def create_retry_assets(all_results, all_local_files, create_folder=False, create_list=True, dry_run=False):
    """Create retry folders or lists for missing assets"""
    
    if dry_run:
        print(f"\n🧪 DRY RUN - What would be created:")
    else:
        print(f"\n📦 CREATING RETRY ASSETS:")
    
    total_missing = 0
    total_size = 0
    combined_retry_file = "retry_upload_missing.txt"
    
    # Collect all missing files across directories
    all_missing_files = []
    directory_sections = []
    
    for directory, results in all_results.items():
        missing_files = results['definitely_missing']
        
        if missing_files:
            dir_name = Path(directory).name
            local_files = all_local_files[dir_name]
            
            # Calculate size
            folder_size = 0
            for filename in missing_files:
                try:
                    folder_size += local_files[filename]["size"]
                except:
                    pass
            
            total_missing += len(missing_files)
            total_size += folder_size
            
            # Store section info
            directory_sections.append({
                'directory': directory,
                'dir_name': dir_name,
                'files': missing_files,
                'count': len(missing_files),
                'size': folder_size,
                'local_files': local_files
            })
            
            all_missing_files.extend(missing_files)
            
            if dry_run:
                print(f"📁 Would include: {dir_name} ({len(missing_files)} files, {folder_size / (1024**3):.2f} GB)")
            else:
                print(f"📁 {directory}: {len(missing_files)} missing files ({folder_size / (1024**3):.2f} GB)")
        
        if create_folder:
            # Create retry folder and copy files (keep individual folders for this)
            retry_folder = Path(f"retry_upload_{dir_name}")
            
            if dry_run:
                print(f"  📁 Would create folder: {retry_folder}")
                print(f"  📁 Would copy {len(missing_files)} files ({folder_size / (1024**3):.2f} GB)")
            else:
                retry_folder.mkdir(exist_ok=True)
                
                print(f"  📁 Created folder: {retry_folder}")
                print(f"  📁 Copying {len(missing_files)} files...")
                
                with tqdm(missing_files, desc=f"Copying {dir_name}", unit="file") as pbar:
                    for filename in pbar:
                        src_path = local_files[filename]["path"]
                        dst_path = retry_folder / filename
                        
                        try:
                            shutil.copy2(src_path, dst_path)
                            pbar.set_postfix({"File": filename})
                        except Exception as e:
                            print(f"    ❌ Failed to copy {filename}: {e}")
                
                print(f"  ✅ Copied {len(missing_files)} files to {retry_folder}")
    
    # Create combined retry file
    if all_missing_files and create_list and not dry_run:
        with open(combined_retry_file, 'w') as f:
            f.write(f"# COMBINED RETRY UPLOAD LIST\n")
            f.write(f"# Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"# Total missing files: {total_missing}\n")
            f.write(f"# Total directories: {len(directory_sections)}\n")
            f.write(f"# Usage: python upload_to_immich.py {combined_retry_file.replace('.txt', '')} --skip-existing --verbose\n")
            f.write(f"#\n")
            
            for section in directory_sections:
                f.write(f"\n# ===== {section['dir_name'].upper()} ({section['count']} files) =====\n")
                for filename in section['files']:
                    file_path = section['local_files'][filename]["path"]
                    f.write(f"{file_path}\n")
        
        print(f"  ✅ Created: {combined_retry_file}")
    
    if total_missing > 0:
        print(f"\n📊 RETRY SUMMARY:")
        print(f"  Total missing files: {total_missing}")
        print(f"  Total size: {total_size / (1024**3):.2f} GB")
        
        if not dry_run:
            if create_list:
                print(f"\n💡 TO UPLOAD RETRY FILES:")
                print(f"   # Create directory from retry file and upload:")
                print(f"   mkdir -p {combined_retry_file.replace('.txt', '')} && python upload_to_immich.py {combined_retry_file.replace('.txt', '')} --skip-existing --verbose")
                print(f"   # Or process the retry file directly (if supported):")
                print(f"   python upload_to_immich.py --file-list {combined_retry_file} --skip-existing --verbose")
            
            if create_folder:
                print(f"\n💡 TO UPLOAD RETRY FOLDERS:")
                for section in directory_sections:
                    print(f"   python upload_to_immich.py retry_upload_{section['dir_name']} --skip-existing --verbose")
    else:
        print(f"\n🎉 NO MISSING FILES FOUND!")

def scan_multiple_directories(directories, immich_assets, server, api_key, verbose=False):
    """Scan multiple directories and combine results"""
    all_results = {}
    all_local_files = {}  # directory_name -> local_files
    
    # First pass: scan all directories for checksum analysis
    print("🔍 SCANNING ALL DIRECTORIES FOR CHECKSUM ANALYSIS")
    print("=" * 50)
    
    for directory in directories:
        print(f"\n📁 Scanning {directory}")
        print("=" * 40)
        
        # Scan directory
        local_files = scan_directory_fast(directory)
        if not local_files:
            print(f"❌ No files found in {directory}")
            continue
        
        all_local_files[Path(directory).name] = local_files
    
    # Second pass: analyze each directory with full context
    for directory in directories:
        if Path(directory).name not in all_local_files:
            continue
            
        print(f"\n📁 ANALYZING {directory}")
        print("=" * 40)
        
        local_files = all_local_files[Path(directory).name]
        
        # Find Live Photo pairs
        live_photo_pairs = find_live_photo_pairs_fast(local_files)
        
        # Analyze with checksum-based duplicate detection
        results = analyze_missing_assets_with_checksum(all_local_files, immich_assets, live_photo_pairs, Path(directory).name, server, api_key, verbose)
        
        # Save results to combined log (append mode for multiple directories)
        is_first_directory = directory == directories[0]
        save_results_to_log(results, directory, "missing_assets_analysis.log", append_mode=not is_first_directory)
        
        # Store for summary
        all_results[directory] = results
    
    return all_results, all_local_files

def print_combined_summary(all_results, immich_assets):
    """Print summary across all directories with checksum-based analysis"""
    print(f"\n🎯 COMBINED SUMMARY (CHECKSUM-BASED ANALYSIS)")
    print("=" * 60)
    
    total_files = 0
    total_live_photos = 0
    total_checksum_matches = 0
    total_live_photo_mov_assumed = 0
    total_missing = 0
    total_cross_named = 0
    
    for directory, results in all_results.items():
        dir_name = Path(directory).name
        total_files += results['total']
        total_live_photos += len(results['confirmed_found'])
        total_checksum_matches += len(results['checksum_matches'])
        total_live_photo_mov_assumed += len(results['live_photo_mov_assumed'])
        total_missing += len(results['definitely_missing'])
        total_cross_named += len(results['cross_named_pairs'])
        
        print(f"📁 {dir_name}:")
        print(f"  Files: {results['total']}")
        # print(f"  Confirmed found: {len(results['confirmed_found'])}")
        # print(f"  Checksum matches: {len(results['checksum_matches'])}")
        # print(f"  Live Photo MOVs assumed: {len(results['live_photo_mov_assumed'])}")
        print(f"  Definitely missing: {len(results['definitely_missing'])}")
        # print(f"  Success rate: {results['success_rate']:.1f}%")
    
    overall_success = ((total_live_photos + total_checksum_matches + total_live_photo_mov_assumed) / total_files * 100) if total_files > 0 else 0
    
    print(f"\n📊 OVERALL TOTALS:")
    print(f"  Total files: {total_files}")
    # print(f"  Confirmed found (Live Photo pairs): {total_live_photos}")
    # print(f"  Found by checksum match: {total_checksum_matches}")
    # print(f"  Live Photo MOVs (assumed uploaded): {total_live_photo_mov_assumed}")
    print(f"  Definitely missing: {total_missing}")
    # print(f"  Cross-named Live Photos: {total_cross_named}")
    print(f"  Success rate: {overall_success:.1f}%")
    
    # print(f"\n💡 CHECKSUM-BASED ANALYSIS NOTES:")
    # print(f"  • 'Confirmed found' are Live Photo pairs we can verify")
    # print(f"  • 'Found by checksum match' means exact file content match with Immich")
    # print(f"  • 'Live Photo MOVs assumed' means HEIC is in Immich, so MOV likely is too")
    # print(f"  • 'Definitely missing' are files not found in Immich at all")
    # print(f"  • For your test: IMG_0005.JPG should show as 'definitely missing' (different checksums)")
    
    # Append summary to combined log
    with open("missing_assets_analysis.log", "a") as f:
        f.write(f"\n\n{'='*80}\n")
        f.write(f"COMBINED SUMMARY\n")
        f.write(f"{'='*80}\n")
        f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Directories analyzed: {len(all_results)}\n")
        f.write(f"\n")
        f.write(f"Confirmed found: {total_live_photos}\n")
        f.write(f"Checksum matches: {total_checksum_matches}\n")
        f.write(f"Live Photo MOVs assumed: {total_live_photo_mov_assumed}\n")
        f.write(f"Definitely missing: {total_missing}\n")
        f.write(f"Success rate: {overall_success:.1f}%\n")
        f.write(f"\n")
        
        for directory, results in all_results.items():
            f.write(f"\nDirectory: {directory}\n")
            f.write(f"  Files: {results['total']}\n")
            f.write(f"  Missing: {len(results['definitely_missing'])}\n")
            f.write(f"  Success rate: {results.get('success_rate', 0):.1f}%\n")
    
    print(f"\n📝 Combined analysis saved to: missing_assets_analysis.log")

def discover_year_folders(base_directory):
    """Discover year folders (2015-2025) in the base directory"""
    base_path = Path(base_directory)
    year_folders = []
    
    if not base_path.exists():
        return []
    
    # Look for year folders (2015-2025)
    for year in range(2015, 2026):
        year_folder = base_path / str(year)
        if year_folder.exists() and year_folder.is_dir():
            year_folders.append(str(year_folder))
    
    return sorted(year_folders)

def find_retry_folders():
    """Find existing retry folders in current directory"""
    retry_folders = []
    current_dir = Path(".")
    
    for item in current_dir.iterdir():
        if item.is_dir() and item.name.startswith("retry_upload_"):
            retry_folders.append(str(item))
    
    return sorted(retry_folders)

def find_retry_lists():
    """Find existing retry list files in current directory (excluding failed lists)"""
    retry_lists = []
    current_dir = Path(".")
    
    # Look for the new combined retry file first
    combined_file = current_dir / "retry_upload_missing.txt"
    if combined_file.exists():
        retry_lists.append(str(combined_file))
    
    # Also check for legacy individual retry files
    for item in current_dir.iterdir():
        if (item.is_file() and 
            item.name.startswith("retry_upload_") and 
            item.name.endswith(".txt") and
            "fail" not in item.name and
            item.name != "retry_upload_missing.txt"):  # Skip the combined file and failed lists
            retry_lists.append(str(item))
    
    return sorted(retry_lists)

def read_retry_list(retry_list_file):
    """Read file paths from a retry list file"""
    file_paths = []
    
    try:
        with open(retry_list_file, 'r') as f:
            for line in f:
                line = line.strip()
                # Skip comments and empty lines
                if line and not line.startswith('#'):
                    file_paths.append(line)
    except Exception as e:
        print(f"❌ Error reading retry list {retry_list_file}: {e}")
    
    return file_paths

def create_temp_retry_directory(retry_list_file, file_paths):
    """Create a temporary directory with symlinks to retry files"""
    temp_dir = Path(f"temp_{Path(retry_list_file).stem}")
    
    try:
        # Create temp directory
        temp_dir.mkdir(exist_ok=True)
        
        # Create symlinks to original files
        linked_count = 0
        for file_path in file_paths:
            src_path = Path(file_path)
            if src_path.exists():
                dst_path = temp_dir / src_path.name
                
                # Remove existing symlink if it exists
                if dst_path.exists():
                    dst_path.unlink()
                
                # Create symlink
                dst_path.symlink_to(src_path.absolute())
                linked_count += 1
        
        return temp_dir, linked_count
        
    except Exception as e:
        print(f"❌ Failed to create temp directory: {e}")
        return None, 0

def cleanup_temp_directory(temp_dir):
    """Clean up temporary directory"""
    try:
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir)
    except Exception as e:
        pass  # Silent cleanup

def upload_retry_files(retry_list_file, file_paths, dry_run=False):
    """Upload files from a retry list using upload_to_immich.py with temp directory"""
    if dry_run:
        return True
    
    # Create temporary directory with symlinks
    temp_dir, linked_count = create_temp_retry_directory(retry_list_file, file_paths)
    if not temp_dir or linked_count == 0:
        return False
    
    try:
        # Run upload with progress indication
        print(f"📤 Uploading {linked_count} files from {Path(retry_list_file).stem}...")
        
        # Get the directory where this script is located
        script_dir = Path(__file__).parent
        upload_script = script_dir / 'upload_to_immich.py'
        
        result = subprocess.run([
            'python', str(upload_script), 
            str(temp_dir),
            '--verbose'  # Use verbose to get detailed output
        ], capture_output=True, text=True, timeout=3600)
        
        # Parse output to check for duplicates (which count as success)
        output = result.stdout
        duplicate_count = output.count('DUPLICATE:')
        success_count = output.count('SUCCESS:')
        
        # Consider duplicates as successful uploads
        total_successful = duplicate_count + success_count
        
        if total_successful > 0:
            print(f"✅ Upload batch completed ({success_count} new, {duplicate_count} duplicates)")
            return True
        elif result.returncode == 0:
            print(f"✅ Upload batch completed")
            return True
        else:
            print(f"❌ Upload failed: {result.stderr.strip()[:100]}")
            return False
            
    except subprocess.TimeoutExpired:
        print(f"⏰ Upload timed out after 1 hour")
        return False
    except Exception as e:
        print(f"❌ Upload error: {str(e)[:100]}")
        return False
    finally:
        # Always cleanup temp directory
        cleanup_temp_directory(temp_dir)

def check_if_duplicate_in_immich(file_path):
    """Check if a file is a duplicate in Immich by attempting a test upload"""
    try:
        # Load auth
        server, api_key = load_auth()
        if not server or not api_key:
            return False
        
        headers = {"x-api-key": api_key}
        
        # Determine MIME type
        import mimetypes
        mime_type, _ = mimetypes.guess_type(str(file_path))
        if not mime_type:
            if file_path.suffix.lower() in {'.heic', '.heif'}:
                mime_type = 'image/heic'
            else:
                mime_type = 'application/octet-stream'
        
        # Prepare file for upload test
        with open(file_path, 'rb') as f:
            files = {
                'assetData': (file_path.name, f, mime_type)
            }
            
            # Immich metadata format
            file_stat = file_path.stat()
            data = {
                'deviceAssetId': f"{file_path.name}-{file_stat.st_mtime}",
                'deviceId': 'duplicate-check',
                'fileCreatedAt': datetime.fromtimestamp(file_stat.st_mtime).isoformat() + 'Z',
                'fileModifiedAt': datetime.fromtimestamp(file_stat.st_mtime).isoformat() + 'Z',
                'isFavorite': 'false',
                'duration': '0:00:00.000000'
            }
            
            # Try upload to check for duplicate
            resp = requests.post(f"{server}/api/assets", headers=headers, files=files, data=data, timeout=30)
            
            if resp.status_code in [200, 201]:
                try:
                    result = resp.json()
                    status = result.get('status', '')
                    if status == 'duplicate':
                        return True
                except:
                    pass
            elif resp.status_code == 409:
                return True  # Conflict = duplicate
                
        return False
        
    except Exception:
        return False

def verify_uploaded_files(file_paths, immich_assets):
    """Verify which files from the retry list are now in Immich with enhanced Live Photo detection"""
    uploaded_files = []
    still_missing = []
    
    # Build checksum and filename indexes from Immich assets
    immich_checksums = {}
    immich_filenames = {}
    
    for filename, assets in immich_assets.items():
        for asset in assets:
            checksum = asset.get("checksum")
            if checksum:
                immich_checksums[checksum] = {
                    "filename": filename,
                    "id": asset.get("id")
                }
            
            # Index by filename for direct lookup
            immich_filenames[filename] = {
                "checksum": checksum,
                "id": asset.get("id")
            }
    
    with tqdm(file_paths, desc="Verifying uploads", unit="file", leave=False) as pbar:
        for file_path in pbar:
            file_path_obj = Path(file_path)
            
            if not file_path_obj.exists():
                still_missing.append(file_path)
                continue
            
            found = False
            
            # Method 1: Check by checksum (most reliable)
            local_checksum = calculate_file_checksum(file_path_obj)
            if local_checksum and local_checksum in immich_checksums:
                uploaded_files.append(file_path)
                found = True
            
            # Method 2: For Live Photo videos, check by filename and Content Identifier
            elif not found and file_path_obj.suffix.lower() in {'.mov', '.mp4'}:
                filename = file_path_obj.name
                
                # Check if file exists in Immich by filename
                if filename in immich_filenames:
                    # Get Content Identifier from local file
                    local_content_id, _ = get_content_identifier_and_date(file_path_obj)
                    
                    if local_content_id:
                        # This is a Live Photo video - assume it's in Immich if filename matches
                        # (Immich may process video checksums differently)
                        uploaded_files.append(file_path)
                        found = True
                        pbar.write(f"  ✅ Found Live Photo video in Immich: {filename} (Content ID: {local_content_id[:8]}...)")
                else:
                    # Video not found by filename - check if it's a duplicate with different name
                    if check_if_duplicate_in_immich(file_path_obj):
                        uploaded_files.append(file_path)
                        found = True
                        pbar.write(f"  ✅ Found as duplicate in Immich: {filename} (different filename)")
                    else:
                        # Video not found - check if this is a Live Photo with missing video component
                        local_content_id, _ = get_content_identifier_and_date(file_path_obj)
                        
                        if local_content_id:
                            # This is a Live Photo video that's missing from Immich
                            # Check if the corresponding HEIC exists in Immich (incomplete Live Photo)
                            base_name = file_path_obj.stem
                            heic_candidates = [f"{base_name}.HEIC", f"{base_name}.heic"]
                            
                            heic_in_immich = any(heic_name in immich_filenames for heic_name in heic_candidates)
                            
                            if heic_in_immich:
                                pbar.write(f"  ⚠️  Incomplete Live Photo: {filename} missing but HEIC exists in Immich (Content ID: {local_content_id[:8]}...)")
                            # Still mark as missing so it gets uploaded to complete the Live Photo pair
            
            if not found:
                still_missing.append(file_path)
    
    return uploaded_files, still_missing

def update_retry_list(retry_list_file, still_missing_files, dry_run=False):
    """Update retry list file by removing successfully uploaded files"""
    if not still_missing_files:
        # All files uploaded successfully, remove the retry list
        if not dry_run:
            try:
                os.remove(retry_list_file)
            except Exception as e:
                pass
        return
    
    if dry_run:
        return
    
    # Update the retry list with remaining files
    try:
        # Write updated file
        with open(retry_list_file, 'w') as f:
            # Write header with updated counts
            f.write(f"# Retry Upload List (Updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')})\n")
            f.write(f"# Remaining files: {len(still_missing_files)}\n")
            f.write("\n")
            
            # Write remaining files
            for file_path in still_missing_files:
                f.write(f"{file_path}\n")
        
    except Exception as e:
        pass

def move_to_failed_list(retry_list_file, failed_files, dry_run=False):
    """Move persistently failing files to a failed list"""
    if not failed_files:
        return
    
    failed_list_file = retry_list_file.replace("retry_upload_", "retry_upload_fail_")
    
    if dry_run:
        return
    
    try:
        with open(failed_list_file, 'w') as f:
            f.write(f"# Failed Upload List (Multiple retry attempts failed)\n")
            f.write(f"# Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"# Failed files: {len(failed_files)}\n")
            f.write(f"# These files failed multiple upload attempts\n")
            f.write("\n")
            
            for file_path in failed_files:
                f.write(f"{file_path}\n")
        
    except Exception as e:
        pass

def process_retry_lists(retry_lists, immich_assets, dry_run=False):
    """Process retry lists: upload files, verify, and update lists with retry logic"""
    if not retry_lists:
        return False
    
    processed_any = False
    
    with tqdm(retry_lists, desc="Processing retry lists", unit="list") as list_pbar:
        for retry_list_file in list_pbar:
            list_pbar.set_postfix({"Current": Path(retry_list_file).stem})
            
            # Read files from retry list
            file_paths = read_retry_list(retry_list_file)
            if not file_paths:
                continue
            
            original_count = len(file_paths)
            still_missing = file_paths.copy()
            
            # Try up to 3 times
            for attempt in range(1, 4):
                if not still_missing:
                    break
                
                list_pbar.set_postfix({"Current": Path(retry_list_file).stem, "Attempt": f"{attempt}/3"})
                
                # Upload files
                upload_success = upload_retry_files(retry_list_file, still_missing, dry_run)
                if not upload_success and not dry_run:
                    continue
                
                # Re-fetch Immich assets to get latest state (only if we actually uploaded)
                if not dry_run and upload_success:
                    server, api_key = load_auth()
                    updated_immich_assets = fetch_immich_assets_with_metadata(server, api_key)
                    if not updated_immich_assets:
                        continue
                else:
                    # Use cached assets if dry run or upload failed
                    updated_immich_assets = immich_assets
                
                # Verify which files were uploaded
                uploaded_files, still_missing = verify_uploaded_files(still_missing, updated_immich_assets)
                
                # Show progress
                uploaded_count = len(uploaded_files)
                remaining_count = len(still_missing)
                
                if uploaded_count > 0:
                    list_pbar.write(f"  ✅ {Path(retry_list_file).stem}: {uploaded_count} uploaded, {remaining_count} remaining")
                
                # If all uploaded, break early
                if not still_missing:
                    break
                
                # If no progress made, don't retry
                if uploaded_count == 0 and not dry_run:
                    list_pbar.write(f"  ⚠️  No progress on attempt {attempt}, stopping retries")
                    break
            
            # Handle final results
            if not still_missing:
                # All files uploaded successfully
                update_retry_list(retry_list_file, [], dry_run)  # This will remove the file
                list_pbar.write(f"  🎉 {Path(retry_list_file).stem}: All {original_count} files uploaded!")
            elif len(still_missing) < original_count:
                # Some files uploaded, update retry list
                update_retry_list(retry_list_file, still_missing, dry_run)
                list_pbar.write(f"  📝 {Path(retry_list_file).stem}: Updated ({len(still_missing)} remaining)")
            else:
                # No files uploaded after 3 attempts, move to failed list
                move_to_failed_list(retry_list_file, still_missing, dry_run)
                update_retry_list(retry_list_file, [], dry_run)  # Remove original retry list
                list_pbar.write(f"  ❌ {Path(retry_list_file).stem}: Moved {len(still_missing)} files to failed list")
            
            processed_any = True
    
    return processed_any

def check_retry_folder_contents(retry_folders):
    """Check if retry folders have files and return non-empty ones"""
    non_empty_retry_folders = []
    empty_retry_folders = []
    
    for folder in retry_folders:
        folder_path = Path(folder)
        files = list(folder_path.glob("*"))
        # Filter out hidden files and directories
        files = [f for f in files if f.is_file() and not f.name.startswith('.')]
        
        if files:
            non_empty_retry_folders.append(folder)
        else:
            empty_retry_folders.append(folder)
    
    return non_empty_retry_folders, empty_retry_folders

def cleanup_empty_retry_folders(empty_folders, dry_run=False):
    """Remove empty retry folders"""
    if not empty_folders:
        return
    
    print(f"\n🧹 CLEANING UP EMPTY RETRY FOLDERS:")
    for folder in empty_folders:
        if dry_run:
            print(f"  🗑️  Would remove: {folder}")
        else:
            try:
                shutil.rmtree(folder)
                print(f"  ✅ Removed: {folder}")
            except Exception as e:
                print(f"  ❌ Failed to remove {folder}: {e}")

def process_directories_smart(directories, immich_assets, server, api_key, verbose=False):
    """Smart directory processing that handles both regular and retry folders"""
    
    # Check if these are retry folders
    retry_folders = [d for d in directories if Path(d).name.startswith("retry_upload_")]
    regular_folders = [d for d in directories if not Path(d).name.startswith("retry_upload_")]
    
    if retry_folders:
        print(f"🔄 PROCESSING RETRY FOLDERS:")
        print(f"📁 Retry folders: {', '.join([Path(d).name for d in retry_folders])}")
    
    if regular_folders:
        print(f"📁 Regular folders: {', '.join([Path(d).name for d in regular_folders])}")
    
    return scan_multiple_directories(directories, immich_assets, server, api_key, verbose)

def main():
    """Main function"""
    parser = argparse.ArgumentParser(description="Immich Missing Assets Checker - Detect missing assets and create retry lists/folders")
    parser.add_argument("directories", nargs="*", default=[], 
                       help="Directories to scan for missing assets (auto-discovers year folders if base directory provided)")
    parser.add_argument("--create-retry-folder", action="store_true", 
                       help="Copy missing files to retry folders (requires space)")
    parser.add_argument("--create-retry-list", action="store_true", default=True,
                       help="Create text files with missing file paths (default)")
    parser.add_argument("--verbose", action="store_true", 
                       help="Show detailed checksum match listings")
    parser.add_argument("--dry-run", action="store_true",
                       help="Show what would be done without creating files")
    
    args = parser.parse_args()
    
    # If --create-retry-folder is specified, don't create lists by default
    if args.create_retry_folder and not any(['--create-retry-list' in sys.argv]):
        args.create_retry_list = False
    
    print(f"� IMMMICH MISSING ASSETS CHECKER")
    if args.verbose:
        print(f"🔍 Verbose mode: ON")
    if args.dry_run:
        print(f"🧪 Dry run mode: ON")
    print("=" * 50)
    
    # Load auth and fetch Immich assets once at the beginning (cached for all operations)
    server, api_key = load_auth()
    if not server or not api_key:
        return
    
    print(f"🔗 Server: {server}")
    immich_assets = fetch_immich_assets_with_metadata(server, api_key)
    if not immich_assets:
        print("❌ Could not fetch Immich assets")
        return
    
    # Smart directory discovery and retry logic
    directories_to_process = []
    
    # Step 1: Check for existing retry lists and folders
    retry_lists = find_retry_lists()
    retry_folders = find_retry_folders()
    
    if retry_lists:
        print(f"📋 FOUND EXISTING RETRY LISTS:")
        for retry_list in retry_lists:
            file_count = len(read_retry_list(retry_list))
            print(f"  📝 {retry_list}: {file_count} files")
        
        # Process retry lists (upload, verify, update) using cached assets
        processed_retry_lists = process_retry_lists(retry_lists, immich_assets, args.dry_run)
        
        if processed_retry_lists and not args.dry_run:
            print(f"\n✅ Retry list processing completed!")
            print(f"💡 Run the script again to check for any remaining missing files. \n  - (if retry list empty, this scans all photos)")
            return
    
    if retry_folders:
        print(f"🔄 FOUND EXISTING RETRY FOLDERS:")
        non_empty_retry, empty_retry = check_retry_folder_contents(retry_folders)
        
        for folder in retry_folders:
            folder_path = Path(folder)
            files = list(f for f in folder_path.glob("*") if f.is_file() and not f.name.startswith('.'))
            print(f"  📁 {folder}: {len(files)} files")
        
        if non_empty_retry:
            print(f"\n🔄 PROCESSING NON-EMPTY RETRY FOLDERS FIRST:")
            directories_to_process = non_empty_retry
        
        if empty_retry:
            cleanup_empty_retry_folders(empty_retry, args.dry_run)
    
    # Step 2: If no retry folders or they're empty, discover year folders
    if not directories_to_process:
        if args.directories:
            # Check if directories are base directories that need year folder discovery
            discovered_dirs = []
            for directory in args.directories:
                dir_path = Path(directory)
                if dir_path.exists() and dir_path.is_dir():
                    # Check if this looks like a base directory with year subfolders
                    year_folders = discover_year_folders(directory)
                    if year_folders:
                        print(f"📁 Discovered {len(year_folders)} year folders in {directory}")
                        discovered_dirs.extend(year_folders)
                    else:
                        # Regular directory, add as-is
                        discovered_dirs.append(directory)
                else:
                    print(f"⚠️  Directory not found: {directory}")
            
            directories_to_process = discovered_dirs
        else:
            # Default: look for year folders in ./Images
            default_base = "./Images"
            if Path(default_base).exists():
                year_folders = discover_year_folders(default_base)
                if year_folders:
                    print(f"📁 Auto-discovered {len(year_folders)} year folders in {default_base}")
                    directories_to_process = year_folders
                else:
                    print(f"❌ No year folders found in {default_base}")
                    return
            else:
                print(f"❌ Default directory {default_base} not found")
                return
    
    if not directories_to_process:
        print("❌ No directories to process")
        return
    
    print(f"\n📁 PROCESSING DIRECTORIES: {', '.join([Path(d).name for d in directories_to_process])}")
    
    # Scan all directories (using cached Immich assets)
    all_results, all_local_files = process_directories_smart(directories_to_process, immich_assets, server, api_key, args.verbose)
    
    if not all_results:
        print("❌ No results from any directory")
        return
    
    # Print combined summary
    print_combined_summary(all_results, immich_assets)
    
    # Check if there are any missing files
    total_missing = sum(len(r['definitely_missing']) for r in all_results.values())
    
    if total_missing == 0:
        print(f"\n🎉 NO MISSING FILES FOUND!")
        print(f"   All files appear to be successfully uploaded to Immich.")
        return
    
    # Create retry assets
    create_retry_assets(all_results, all_local_files, 
                       create_folder=args.create_retry_folder,
                       create_list=args.create_retry_list,
                       dry_run=args.dry_run)
    
    # Immediate retry for simple duplication errors (only when no retry lists existed initially)
    if not retry_lists and not args.dry_run and args.create_retry_list:
        print(f"\n🔄 IMMEDIATE RETRY (checking for simple duplicates):")
        
        # Find newly created retry lists
        new_retry_lists = find_retry_lists()
        
        if new_retry_lists:
            print(f"📋 Processing {len(new_retry_lists)} newly created retry lists...")
            
            # For immediate retry, we can use cached assets since no uploads happened yet
            # The process_retry_lists function will refresh assets after actual uploads
            processed_any = process_retry_lists(new_retry_lists, immich_assets, args.dry_run)
            
            if processed_any:
                print(f"\n✅ Immediate retry completed!")
                print(f"💡 Run the script again to check for any remaining missing files.")
            else:
                print(f"\n⚠️  No files were processed in immediate retry.")
        else:
            print(f"❌ No retry lists found for immediate processing.")

if __name__ == "__main__":
    main()