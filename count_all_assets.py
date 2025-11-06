#!/usr/bin/env python3
"""
Count all assets in Images directory for Immich upload analysis
"""

import os
from pathlib import Path
from collections import defaultdict, Counter
from tqdm import tqdm

def get_content_identifier(file_path):
    """Extract Content Identifier from EXIF data for Live Photo detection (optimized)"""
    ext = file_path.suffix.lower()
    
    # Only extract Content Identifier for files that might be Live Photos
    if ext not in {'.mov', '.heic', '.mp4'}:
        return None
    
    try:
        import subprocess
        import json
        
        # Don't use -fast2 as it skips Content Identifier metadata
        result = subprocess.run([
            'exiftool', '-ContentIdentifier', '-json', str(file_path)
        ], capture_output=True, text=True, timeout=8)  # Reasonable timeout
        
        if result.returncode == 0:
            data = json.loads(result.stdout)[0]
            return data.get('ContentIdentifier')
        return None
    except subprocess.TimeoutExpired:
        # Skip files that take too long
        return None
    except:
        return None

def get_content_identifier_and_date(file_path):
    """Extract Content Identifier and creation date from EXIF data"""
    ext = file_path.suffix.lower()
    
    # Only extract EXIF for files that might be Live Photos
    if ext not in {'.mov', '.heic', '.mp4'}:
        return None, None
    
    try:
        import subprocess
        import json
        from datetime import datetime
        
        result = subprocess.run([
            'exiftool', '-ContentIdentifier', '-CreateDate', '-DateTimeOriginal', '-json', str(file_path)
        ], capture_output=True, text=True, timeout=8)
        
        if result.returncode == 0:
            metadata = json.loads(result.stdout)[0]
            
            # Get Content Identifier
            content_id = metadata.get('ContentIdentifier')
            
            # Get creation date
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
    except:
        pass
    
    return None, None

def analyze_all_assets(directory):
    """Analyze all assets in directory for Immich upload planning"""
    
    print(f"🔍 Scanning {directory} for all assets...")
    
    # Track all files by extension
    all_files = []
    file_extensions = Counter()
    
    # Special tracking
    mov_files = []
    heic_files = set()  # Store base names for Live Photo matching
    aae_files = []
    
    # First pass: collect all file paths
    print("📁 Collecting file paths...")
    file_paths = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if not file.startswith('.'):
                file_paths.append(Path(root) / file)
    
    # Second pass: analyze files with progress bar
    print(f"📊 Analyzing {len(file_paths)} files...")
    with tqdm(file_paths, desc="Scanning files", unit="file") as pbar:
        for file_path in pbar:
            ext = file_path.suffix.lower()
            
            all_files.append(file_path)
            file_extensions[ext] += 1
            
            # Special handling for Live Photos and AAE
            if ext == '.mov':
                mov_files.append(file_path)
            elif ext in {'.heic', '.heif'}:
                heic_files.add(file_path.stem)  # Store base name for matching
            elif ext == '.aae':
                aae_files.append(file_path)
            
            # Update progress bar with current stats
            pbar.set_postfix({
                "MOV": len(mov_files), 
                "HEIC": len([f for f in all_files if f.suffix.lower() in {'.heic', '.heif'}]),
                "AAE": len(aae_files)
            })
    
    print(f"✅ Found {len(all_files)} total files")
    
    # Identify Live Photos using Content Identifier (more accurate than filename matching)
    print("🔍 Analyzing Live Photos using Content Identifier...")
    
    live_photo_movs = []
    regular_videos = []
    
    # Get Content Identifiers for HEIC files with progress bar
    heic_files_list = [f for f in all_files if f.suffix.lower() in {'.heic', '.heif'}]
    heic_content_ids = set()
    
    if heic_files_list:
        print(f"📱 Extracting Content IDs from {len(heic_files_list)} HEIC files...")
        with tqdm(heic_files_list, desc="HEIC Content IDs", unit="file") as pbar:
            for heic_file in pbar:
                content_id = get_content_identifier(heic_file)
                if content_id:
                    heic_content_ids.add(content_id)
                pbar.set_postfix({"Found": len(heic_content_ids)})
    
    print(f"✅ Found {len(heic_content_ids)} HEIC files with Content Identifiers")
    
    # Check MOV files against HEIC Content Identifiers with progress bar
    if mov_files:
        print(f"🎬 Checking {len(mov_files)} MOV files for Live Photo pairs...")
        with tqdm(mov_files, desc="MOV Analysis", unit="file") as pbar:
            for mov_file in pbar:
                content_id = get_content_identifier(mov_file)
                if content_id and content_id in heic_content_ids:
                    live_photo_movs.append(mov_file)
                    pbar.set_postfix({"Live Photos": len(live_photo_movs), "Regular": len(regular_videos)})
                else:
                    # Fallback to filename matching for files without Content Identifier
                    mov_base_name = mov_file.stem
                    if mov_base_name in heic_files:
                        live_photo_movs.append(mov_file)
                        pbar.set_postfix({"Live Photos": len(live_photo_movs), "Regular": len(regular_videos)})
                    else:
                        regular_videos.append(mov_file)
                        pbar.set_postfix({"Live Photos": len(live_photo_movs), "Regular": len(regular_videos)})
    
    print(f"✅ Live Photo analysis complete: {len(live_photo_movs)} Live Photo MOVs, {len(regular_videos)} regular videos")
    
    # Calculate totals
    total_files = len(all_files)
    total_aae = len(aae_files)
    total_live_photos = len(live_photo_movs)  # Count of Live Photo MOV files
    total_regular_videos = len(regular_videos)
    
    # For Immich upload: exclude AAE files and Live Photo MOV files (to avoid double-counting)
    # Keep HEIC files (they represent the Live Photos) and regular videos
    immich_upload_count = total_files - total_aae - total_live_photos
    
    print(f"\n📊 ASSET ANALYSIS:")
    print(f"=" * 60)
    print(f"📁 Total Files: {total_files:,}")
    print(f"🔧 AAE Files (metadata): {total_aae:,}")
    print(f"📱 Live Photo MOV files: {total_live_photos:,}")
    print(f"🎬 Regular Videos: {total_regular_videos:,}")
    print(f"📤 Upload to Immich: {immich_upload_count:,} files")
    print(f"   (Total - AAE - Live Photo MOVs = {total_files:,} - {total_aae:,} - {total_live_photos:,})")
    
    print(f"\n📋 FILE TYPES:")
    print(f"-" * 40)
    
    # Sort extensions by count (descending)
    sorted_extensions = sorted(file_extensions.items(), key=lambda x: x[1], reverse=True)
    
    for ext, count in sorted_extensions:
        ext_display = ext if ext else "(no extension)"
        percentage = (count / total_files) * 100
        
        # Add special notes for key file types
        note = ""
        if ext.lower() == '.aae':
            note = " (excluded from Immich)"
        elif ext.lower() == '.mov':
            note = f" ({total_live_photos:,} Live Photos + {total_regular_videos:,} videos)"
        elif ext.lower() in {'.heic', '.heif'}:
            note = " (includes Live Photos)"
        
        print(f"  {ext_display:<8} {count:>6,} files ({percentage:>5.1f}%){note}")
    
    # Build mapping of Live Photo HEIC files (optimized approach)
    live_photo_heic_files = set()
    
    # Build Content Identifier index for HEIC files (much faster than nested loops)
    print("🔗 Building HEIC Content Identifier index...")
    heic_content_id_map = {}  # content_id -> heic_file
    
    heic_files_list = [f for f in all_files if f.suffix.lower() in {'.heic', '.heif'}]
    with tqdm(heic_files_list, desc="Indexing HEIC", unit="file", leave=False) as pbar:
        for heic_file in pbar:
            heic_content_id, _ = get_content_identifier_and_date(heic_file)
            if heic_content_id:
                heic_content_id_map[heic_content_id] = heic_file
    
    # Now map Live Photo MOVs to their HEIC counterparts using the index
    print("🔗 Mapping Live Photo pairs...")
    with tqdm(live_photo_movs, desc="Mapping pairs", unit="file", leave=False) as pbar:
        for mov_file in pbar:
            mov_content_id, _ = get_content_identifier_and_date(mov_file)
            if mov_content_id and mov_content_id in heic_content_id_map:
                live_photo_heic_files.add(heic_content_id_map[mov_content_id])
    
    print(f"✅ Found {len(live_photo_heic_files)} Live Photo HEIC files")
    
    # Year-by-year breakdown
    year_stats = defaultdict(lambda: {
        'total': 0, 'aae': 0, 'live_photos_mov': 0, 'live_photos_heic': 0, 
        'regular_videos': 0, 'regular_heic': 0, 'jpg': 0, 'png': 0, 'other': 0
    })
    
    for file_path in all_files:
        # Extract year from path
        year = None
        for part in file_path.parts:
            if part.isdigit() and len(part) == 4:
                year = part
                break
        
        if year:
            ext = file_path.suffix.lower()
            year_stats[year]['total'] += 1
            
            if ext == '.aae':
                year_stats[year]['aae'] += 1
            elif ext in {'.heic', '.heif'}:
                # Check if this HEIC is part of a Live Photo
                if file_path in live_photo_heic_files:
                    year_stats[year]['live_photos_heic'] += 1
                else:
                    year_stats[year]['regular_heic'] += 1
            elif ext in {'.jpg', '.jpeg'}:
                year_stats[year]['jpg'] += 1
            elif ext == '.png':
                year_stats[year]['png'] += 1
            else:
                year_stats[year]['other'] += 1
    
    # Add Live Photo MOV and regular video counts to year stats
    for mov_file in live_photo_movs:
        year = None
        for part in mov_file.parts:
            if part.isdigit() and len(part) == 4:
                year = part
                break
        if year:
            year_stats[year]['live_photos_mov'] += 1
    
    for video_file in regular_videos:
        year = None
        for part in video_file.parts:
            if part.isdigit() and len(part) == 4:
                year = part
                break
        if year:
            year_stats[year]['regular_videos'] += 1
    
    if year_stats:
        print(f"\n📅 BY YEAR (DETAILED BREAKDOWN):")
        print(f"-" * 120)
        print(f"{'Year':<6} {'Total':<8} {'Live':<6} {'Reg':<6} {'JPG':<6} {'PNG':<6} {'Live':<6} {'Video':<6} {'AAE':<6} {'Initial':<8} {'Final':<8}")
        print(f"{'':6} {'':8} {'HEIC':6} {'HEIC':6} {'':6} {'':6} {'MOV':6} {'':6} {'':6} {'Upload':8} {'Upload':8}")
        print(f"-" * 120)
        
        for year in sorted(year_stats.keys()):
            stats = year_stats[year]
            total_heic = stats['live_photos_heic'] + stats['regular_heic']
            upload_count = stats['total'] - stats['aae'] - stats['live_photos_mov']  # Final upload count (excludes AAE and Live Photo MOVs)
            initial_upload = stats['total'] - stats['aae']  # Initial count shown in WebUI (excludes only AAE)
            
            print(f"{year:<6} {stats['total']:<8,} {stats['live_photos_heic']:<6,} {stats['regular_heic']:<6,} {stats['jpg']:<6,} "
                  f"{stats['png']:<6,} {stats['live_photos_mov']:<6,} {stats['regular_videos']:<6,} "
                  f"{stats['aae']:<6,} {initial_upload:<8,} {upload_count:<8,}")
        
        # Add totals row
        total_all = sum(stats['total'] for stats in year_stats.values())
        total_live_heic = sum(stats['live_photos_heic'] for stats in year_stats.values())
        total_reg_heic = sum(stats['regular_heic'] for stats in year_stats.values())
        total_jpg = sum(stats['jpg'] for stats in year_stats.values())
        total_png = sum(stats['png'] for stats in year_stats.values())
        total_live_mov = sum(stats['live_photos_mov'] for stats in year_stats.values())
        total_reg_videos = sum(stats['regular_videos'] for stats in year_stats.values())
        total_aae = sum(stats['aae'] for stats in year_stats.values())
        total_initial = total_all - total_aae
        total_final = total_all - total_aae - total_live_mov
        
        print(f"-" * 120)
        print(f"{'TOTAL':<6} {total_all:<8,} {total_live_heic:<6,} {total_reg_heic:<6,} {total_jpg:<6,} "
              f"{total_png:<6,} {total_live_mov:<6,} {total_reg_videos:<6,} "
              f"{total_aae:<6,} {total_initial:<8,} {total_final:<8,}")
    
    # Calculate initial upload count (what WebUI shows initially)
    initial_upload_count = total_files - total_aae
    
    print(f"\n🎯 IMMICH UPLOAD SUMMARY:")
    print(f"=" * 50)
    print(f"Initial upload count (WebUI): {initial_upload_count:,} files")
    print(f"  (Total - AAE = {total_files:,} - {total_aae:,})")
    print(f"Final upload count (actual): {immich_upload_count:,} files")
    print(f"  (Initial - Live Photo MOVs = {initial_upload_count:,} - {total_live_photos:,})")
    print(f"")
    print(f"Files excluded from upload:")
    print(f"  • AAE files: {total_aae:,} (metadata only)")
    print(f"  • Live Photo MOVs: {total_live_photos:,} (HEIC represents the Live Photo)")
    print(f"Files included in upload:")
    print(f"  • HEIC files: {file_extensions.get('.heic', 0) + file_extensions.get('.heif', 0):,} (includes Live Photos)")
    print(f"  • Regular videos: {total_regular_videos:,}")
    print(f"  • Other photos: {immich_upload_count - (file_extensions.get('.heic', 0) + file_extensions.get('.heif', 0)) - total_regular_videos:,}")
    
    return {
        'total_files': total_files,
        'aae_files': total_aae,
        'live_photos': total_live_photos,
        'regular_videos': total_regular_videos,
        'immich_upload_count': immich_upload_count,
        'file_extensions': dict(file_extensions)
    }

def analyze_all_assets_fast(directory):
    """Fast asset analysis - just count files by type and exclude AAE files"""
    
    print(f"🔍 Quick scan of {directory}...")
    
    # Track files by year and extension
    year_stats = defaultdict(lambda: defaultdict(int))
    total_stats = defaultdict(int)
    
    # Collect all file paths
    file_paths = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if not file.startswith('.'):
                file_paths.append(Path(root) / file)
    
    # Analyze files with progress bar
    with tqdm(file_paths, desc="Scanning files", unit="file") as pbar:
        for file_path in pbar:
            ext = file_path.suffix.lower()
            
            # Extract year from path
            year = None
            for part in file_path.parts:
                if part.isdigit() and len(part) == 4:
                    year = part
                    break
            
            if year:
                year_stats[year][ext] += 1
                year_stats[year]['total'] += 1
            
            total_stats[ext] += 1
            total_stats['total'] += 1
    
    # Print results
    print(f"\n📊 QUICK ASSET OVERVIEW:")
    print(f"=" * 60)
    
    if year_stats:
        print(f"📅 BY YEAR/FOLDER:")
        print(f"-" * 80)
        print(f"{'Year':<6} {'Total':<8} {'Upload':<8} {'HEIC':<6} {'JPG':<6} {'MOV':<6} {'MP4':<6} {'PNG':<6} {'AAE':<6}")
        print(f"-" * 80)
        
        for year in sorted(year_stats.keys()):
            stats = year_stats[year]
            aae_count = stats.get('.aae', 0)
            upload_count = stats['total'] - aae_count
            
            print(f"{year:<6} {stats['total']:<8,} {upload_count:<8,} "
                  f"{stats.get('.heic', 0) + stats.get('.heif', 0):<6,} "
                  f"{stats.get('.jpg', 0) + stats.get('.jpeg', 0):<6,} "
                  f"{stats.get('.mov', 0):<6,} {stats.get('.mp4', 0):<6,} "
                  f"{stats.get('.png', 0):<6,} {aae_count:<6,}")
    
    # Overall totals
    total_files = total_stats['total']
    total_aae = total_stats.get('.aae', 0)
    upload_count = total_files - total_aae
    
    print(f"\n🎯 OVERALL TOTALS:")
    print(f"=" * 40)
    print(f"📁 Total files: {total_files:,}")
    print(f"🔧 AAE files (excluded): {total_aae:,}")
    print(f"📤 Files for Immich: {upload_count:,}")
    print(f"📈 Upload percentage: {(upload_count/total_files*100):.1f}%")
    
    print(f"\n💡 For detailed Live Photo analysis, use: --detailed")
    
    return {
        'total_files': total_files,
        'aae_files': total_aae,
        'upload_count': upload_count,
        'year_stats': dict(year_stats)
    }

if __name__ == "__main__":
    import sys
    import argparse
    
    parser = argparse.ArgumentParser(description="Count and analyze assets for Immich upload")
    parser.add_argument("directory", nargs="?", default="./Images", help="Directory to analyze")
    parser.add_argument("--detailed", action="store_true", help="Perform detailed Live Photo analysis using Content Identifiers")
    
    args = parser.parse_args()
    
    if not Path(args.directory).exists():
        print(f"❌ Directory {args.directory} does not exist")
        sys.exit(1)
    
    if args.detailed:
        print("🔬 DETAILED ANALYSIS MODE (includes Live Photo detection)")
        results = analyze_all_assets(args.directory)
    else:
        print("⚡ QUICK ANALYSIS MODE (fast overview)")
        results = analyze_all_assets_fast(args.directory)
    
    # Calculate initial upload count for insights
    initial_upload_count = results['total_files'] - results['aae_files']
    
    # print(f"\n💡 KEY INSIGHTS:")
    # print(f"=" * 50)
    # live_pct = (results['live_photos'] / (results['live_photos'] + results['regular_videos'])) * 100 if (results['live_photos'] + results['regular_videos']) > 0 else 0
    # aae_pct = (results['aae_files'] / results['total_files']) * 100
    # initial_upload_pct = (initial_upload_count / results['total_files']) * 100
    # final_upload_pct = (results['immich_upload_count'] / results['total_files']) * 100
    
    # print(f"• {live_pct:.1f}% of MOV files are Live Photos")
    # print(f"• {aae_pct:.1f}% of files are AAE metadata files")
    # print(f"• WebUI will initially show {initial_upload_pct:.1f}% of files for upload")
    # print(f"• WebUI will finally process {final_upload_pct:.1f}% of files as unique assets")
    # print(f"• Difference: {results['live_photos']:,} Live Photo MOVs get deduplicated")
    # print(f"• Total excluded: {results['aae_files'] + results['live_photos']:,} files (saves upload time)")