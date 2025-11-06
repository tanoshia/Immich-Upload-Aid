#!/usr/bin/env python3
"""
UPLOAD IMAGES TO IMMICH VIA API
===============================

Uploads images and videos to Immich using the API with progress tracking,
error handling, and duplicate detection. More reliable than web UI drag-and-drop.
Compatible with Immich v2.1.0+ API endpoints.

USAGE:
  python upload_to_immich.py <directory> [--by-folder] [--skip-existing] [--max-connections #] [--batch-size #] [--test #] [--verbose] [--dry-run]

KEY FEATURES:
- Progress bars for upload tracking with success/error counts
- Comprehensive error logging and retry logic with resume capability
- Supports all image and video formats that Immich accepts
- Network resilience with configurable timeouts and retry logic
- Immich v2.1.0+ API compatibility
- Smart duplicate detection: checksum-based for photos, Live Photo detection for MOVs
- Folder-by-folder processing for organized uploads
- Configurable connection limits and batch processing to prevent server overload
- Automatic resume capability via checkpoint files

EXAMPLES:
  python upload_to_immich.py ./Images --dry-run                    # Preview what would be uploaded
  python upload_to_immich.py ./Images --by-folder --skip-existing  # Process year folders one at a time
  python upload_to_immich.py ./Images --max-connections 3 --batch-size 100  # Server-friendly upload
  python upload_to_immich.py ./Images/2022 --verbose               # Upload single folder with detailed logging
  python upload_to_immich.py ./Images --skip-existing              # Skip existing files (smart detection)
  python upload_to_immich.py ./Images --test 10                    # Test upload with first 10 files

PROCESSING MODES:
- Standard Mode: Upload all files in directory recursively
- Folder-by-Folder Mode (--by-folder): Process subfolders alphabetically (e.g., 2015, 2016, 2017...)
- Batch Mode (--batch-size N): Upload in batches with pauses to prevent server overload
- Resume Mode: Automatically resume interrupted uploads using checkpoint files

SKIP-EXISTING BEHAVIOR:
- Photos (HEIC, JPG, PNG, etc.): Skipped by exact checksum matching
- Live Photo MOVs: Skipped by detecting paired HEIC files  
- Standalone videos: May upload and get duplicate response (Immich processes videos)

NETWORK RESILIENCE:
- Configurable connection limits (--max-connections) to prevent server overload
- Dynamic timeouts based on file size (2 seconds per MB, max 5 minutes)
- 3-retry logic with exponential backoff for connection errors
- Rate limiting with automatic pauses between uploads

SUPPORTED FILE TYPES:
- Images: .jpg, .jpeg, .png, .gif, .bmp, .tiff, .tif, .webp, .heic, .heif, .avif
- RAW Images: .dng, .cr2, .nef, .arw, .raf, .orf, .rw2, .pef, .srw, .x3f
- Videos: .mp4, .mov, .avi, .mkv, .webm, .3gp, .m4v, .mpg, .mpeg, .wmv, .flv, .asf, .m2ts, .mts, .ts
- Excluded: .aae (metadata only), .dat, .tmp, .ds_store

SPECIAL FILE HANDLING:
- Live Photos: Both HEIC and MOV files uploaded, Immich automatically pairs them
- AAE files: Skipped (Apple metadata files not needed by Immich)
- Duplicate Detection: Uses filename and checksum matching
- Large Files: Handles large video files with proper timeout settings

SPACE REQUIREMENTS:
- No extra space needed (direct upload from source)
- Log files: Minimal space for upload_results.log and upload_errors.log
- Checkpoint file: upload_checkpoint.txt for resume capability (cleaned up on completion)
- Network bandwidth: Depends on file sizes and count

ASSUMPTIONS:
- Immich server is running and accessible
- API key is configured in ~/.config/immich/auth.yml
- Network connection is stable for large uploads
- Sufficient bandwidth for upload volume
- Files have been timezone-corrected if needed (run photo/video timezone scripts first)

TECHNICAL DETAILS:
- Uses Immich v2.1.0+ /api/assets endpoint
- Dynamic timeouts with 3-retry logic for network resilience
- Connection pooling with configurable limits (default: 5 concurrent connections)
- Proper MIME type detection for all supported formats
- Metadata format compatible with Immich requirements
- Comprehensive error logging and recovery with resume capability
- Progress tracking with real-time success/error counters and file size display
- Checkpoint-based resume system for interrupted uploads

UPLOAD EXPECTATIONS (based on analysis):
- Total files in collection: ~29,162
- Files to upload: ~21,227 (72.8% of total)
- Files excluded: ~7,935 (AAE files + Live Photo MOVs)
- WebUI will initially show ~26,460 files, then deduplicate to ~21,227
- Live Photo deduplication: ~5,233 MOV files paired with HEIC files
"""

import os
import sys
import yaml
import requests
import json
from pathlib import Path
from tqdm import tqdm
import hashlib
import mimetypes
from datetime import datetime
import argparse
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Configuration
AUTH_FILE = Path.home() / ".config" / "immich" / "auth.yml"
UPLOAD_LOG_FILE = Path("upload_results.log")
ERROR_LOG_FILE = Path("upload_errors.log")

# Supported file extensions (based on Immich documentation)
SUPPORTED_EXTENSIONS = {
    # Images
    '.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.tif', '.webp',
    '.heic', '.heif', '.avif', '.dng', '.cr2', '.nef', '.arw', '.raf', 
    '.orf', '.rw2', '.pef', '.srw', '.x3f',
    # Videos  
    '.mp4', '.mov', '.avi', '.mkv', '.webm', '.3gp', '.m4v', '.mpg', 
    '.mpeg', '.wmv', '.flv', '.asf', '.m2ts', '.mts', '.ts'
}

# Files to skip (Immich doesn't use these)
SKIP_EXTENSIONS = {'.aae', '.dat', '.tmp', '.ds_store'}

def load_auth():
    """Load Immich server URL and API key from ~/.config/immich/auth.yml"""
    try:
        with open(AUTH_FILE, "r") as f:
            cfg = yaml.safe_load(f)
        return cfg["url"], cfg["key"]
    except Exception as e:
        print(f"❌ Error loading auth config from {AUTH_FILE}: {e}")
        print("Make sure the file exists with 'url' and 'key' fields")
        sys.exit(1)

def calculate_file_hash(file_path):
    """Calculate SHA1 hash of file for duplicate detection (returns Base64 format to match Immich)"""
    try:
        hash_sha1 = hashlib.sha1()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_sha1.update(chunk)
        # Convert to Base64 format to match Immich's checksum format
        import base64
        return base64.b64encode(hash_sha1.digest()).decode('utf-8')
    except Exception as e:
        return None

def get_content_identifier(file_path):
    """Extract Content Identifier from EXIF data for Live Photo detection"""
    ext = file_path.suffix.lower()
    
    # Only extract Content Identifier for files that might be Live Photos
    if ext not in {'.mov', '.heic', '.mp4'}:
        return None
    
    try:
        import subprocess
        result = subprocess.run([
            'exiftool', '-ContentIdentifier', '-json', str(file_path)
        ], capture_output=True, text=True, timeout=10)
        
        if result.returncode == 0:
            import json
            data = json.loads(result.stdout)[0]
            
            # Return Content Identifier if it exists
            return data.get('ContentIdentifier')
        return None
    except:
        return None


def get_existing_assets(server, api_key):
    """Get list of existing assets from Immich indexed by checksum for skip-existing functionality"""
    headers = {"x-api-key": api_key}
    existing_checksums = {}
    
    print("📥 Fetching existing assets from Immich...")
    
    try:
        # Use the search API to get all assets with checksums
        payload = {"take": 1000, "withExif": False}
        next_page = None
        total_fetched = 0
        
        with tqdm(desc="Fetching assets", unit="asset") as pbar:
            while True:
                if next_page:
                    payload["page"] = next_page
                
                resp = requests.post(f"{server}/api/search/metadata", headers=headers, json=payload, timeout=30)
                resp.raise_for_status()
                data = resp.json()
                
                # Handle v2.1.0 response format: data.assets.items
                assets_data = data.get("assets", {})
                items = assets_data.get("items", [])
                if not items:
                    break
                
                for asset in items:
                    # Index by checksum for efficient skip-existing lookup
                    filename = asset.get("originalFileName")
                    checksum = asset.get("checksum")
                    if filename and checksum:

                        existing_checksums[checksum] = {
                            "id": asset.get("id"),
                            "filename": filename,
                            "originalPath": asset.get("originalPath", ""),
                            "createdAt": asset.get("createdAt", "")
                        }
                
                total_fetched += len(items)
                pbar.update(len(items))
                pbar.set_postfix({"Total": len(existing_checksums), "Fetched": total_fetched})
                
                # Handle v2.1.0 pagination
                assets_data = data.get("assets", {})
                next_page = assets_data.get("nextPage")
                
                if next_page:
                    payload["page"] = next_page
                else:
                    break
        
        print(f"✅ Found {len(existing_checksums)} existing assets (fetched {total_fetched} total)")
        return existing_checksums
        
    except Exception as e:
        print(f"⚠️  Warning: Could not fetch existing assets: {e}")
        print("Proceeding without duplicate detection...")
        return {}



def upload_file(server, api_key, file_path, existing_assets=None, skip_existing=False, session=None):
    """Upload a single file to Immich v2.1.0"""
    headers = {"x-api-key": api_key}
    
    # Check if we should skip this file based on existing assets
    if skip_existing and existing_assets:
        file_checksum = calculate_file_hash(file_path)
        if file_checksum and file_checksum in existing_assets:
            asset_info = existing_assets[file_checksum]
            return "skipped", f"Already exists in Immich as '{asset_info['filename']}' (ID: {asset_info['id']})"
        

        
        # Special handling for MOV files that might be Live Photos
        if file_path.suffix.lower() in {'.mov', '.mp4'}:
            # Check if this is a Live Photo by looking for Content Identifier
            content_id = get_content_identifier(file_path)
            
            if content_id:
                # Look for HEIC file with same Content Identifier in existing assets
                for checksum, asset_info in existing_assets.items():
                    # We'd need to check if the HEIC has the same Content Identifier
                    # For now, fall back to filename matching as a heuristic
                    heic_name = file_path.stem + '.HEIC'
                    heic_name_alt = file_path.stem + '.heic'
                    if asset_info['filename'] in [heic_name, heic_name_alt]:
                        return "skipped", f"Live Photo MOV paired with existing HEIC '{asset_info['filename']}' (ID: {asset_info['id']})"
            
            # If no Content Identifier or no matching HEIC found, this might be a standalone video
            # The fact that we're here means the MOV wasn't found by checksum in existing_assets
            # This could be because:
            # 1. It's a new file that needs to be uploaded
            # 2. It exists but wasn't returned by the search API (API limitation)
            # We'll let it proceed to upload and rely on Immich's duplicate detection
    
    # Retry logic for network resilience
    max_retries = 3
    for attempt in range(max_retries):
        try:
            # Determine MIME type
            mime_type, _ = mimetypes.guess_type(str(file_path))
            if not mime_type:
                if file_path.suffix.lower() in {'.heic', '.heif'}:
                    mime_type = 'image/heic'
                else:
                    mime_type = 'application/octet-stream'
            
            # Prepare file for upload (Immich v2.1.0 format)
            with open(file_path, 'rb') as f:
                files = {
                    'assetData': (file_path.name, f, mime_type)
                }
                
                # Immich v2.1.0 metadata format
                file_stat = file_path.stat()
                data = {
                    'deviceAssetId': f"{file_path.name}-{file_stat.st_mtime}",
                    'deviceId': 'upload-script',
                    'fileCreatedAt': datetime.fromtimestamp(file_stat.st_mtime).isoformat() + 'Z',
                    'fileModifiedAt': datetime.fromtimestamp(file_stat.st_mtime).isoformat() + 'Z',
                    'isFavorite': 'false',
                    'duration': '0:00:00.000000'
                }
                
                # Try the correct v2.1.0 upload endpoint with timeout
                # Use longer timeout for large files
                file_size_mb = file_stat.st_size / (1024 * 1024)
                timeout = min(300, max(60, int(file_size_mb * 2)))  # 2 seconds per MB, max 5 minutes
                
                # Use session if provided, otherwise fall back to requests
                if session:
                    resp = session.post(f"{server}/api/assets", headers=headers, files=files, data=data, timeout=timeout)
                else:
                    resp = requests.post(f"{server}/api/assets", headers=headers, files=files, data=data, timeout=timeout)
                
                if resp.status_code == 200 or resp.status_code == 201:
                    try:
                        result = resp.json()
                        asset_id = result.get('id', 'unknown')
                        status = result.get('status', '')
                        if status == 'duplicate':
                            return "duplicate", f"Already exists in Immich (ID: {asset_id})"
                        return "success", f"Uploaded successfully (ID: {asset_id})"
                    except:
                        return "success", f"Uploaded successfully (response: {resp.status_code})"
                elif resp.status_code == 409:
                    return "duplicate", "Already exists in Immich"
                else:
                    return "error", f"HTTP {resp.status_code}: {resp.text[:200]}"
                    
        except requests.exceptions.Timeout:
            if attempt < max_retries - 1:
                continue  # Retry on timeout
            return "error", f"Upload timed out after {max_retries} attempts (file size: {file_size_mb:.1f}MB)"
        except requests.exceptions.ConnectionError:
            if attempt < max_retries - 1:
                import time
                time.sleep(2 ** attempt)  # Exponential backoff
                continue
            return "error", f"Connection error after {max_retries} attempts"
        except Exception as e:
            if attempt < max_retries - 1:
                continue  # Retry on other exceptions
            return "error", f"Exception after {max_retries} attempts: {str(e)[:200]}"

def create_session_with_retries(max_connections=5):
    """Create a requests session with connection pooling and retry strategy"""
    session = requests.Session()
    
    # Configure retry strategy
    retry_strategy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["POST", "GET"]
    )
    
    # Configure HTTP adapter with connection pooling
    adapter = HTTPAdapter(
        max_retries=retry_strategy,
        pool_connections=max_connections,  # Configurable concurrent connections
        pool_maxsize=max_connections
    )
    
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    
    return session

def upload_directory(directory, server, api_key, dry_run=False, skip_existing=False, verbose=False, test_count=None, batch_size=0, max_connections=5):
    """Upload all supported files from a directory"""
    
    print(f"🔍 Scanning {directory} for supported files...")
    
    # Find all supported files
    all_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            ext = Path(file).suffix.lower()
            if (not file.startswith('.') and 
                ext in SUPPORTED_EXTENSIONS and 
                ext not in SKIP_EXTENSIONS):
                all_files.append(Path(root) / file)
    
    if not all_files:
        print("❌ No supported files found")
        return
    
    print(f"📁 Found {len(all_files)} supported files")
    
    # Limit files for testing if requested
    if test_count:
        all_files = all_files[:test_count]
        print(f"🧪 Test mode: Limited to first {len(all_files)} files")
    
    # Create session with connection pooling
    session = create_session_with_retries(max_connections)
    
    # Get existing assets if skip_existing is enabled
    existing_assets = {}
    if skip_existing:
        existing_assets = get_existing_assets(server, api_key)
    
    if dry_run:
        print("📋 DRY RUN - Files that would be uploaded:")
        for file_path in all_files[:10]:  # Show first 10
            print(f"  • {file_path}")
        if len(all_files) > 10:
            print(f"  ... and {len(all_files) - 10} more files")
        return
    
    # Upload files with progress tracking
    print(f"📤 Uploading files to Immich...")
    
    success_count = 0
    error_count = 0
    skipped_count = 0
    duplicate_count = 0
    
    # Clear previous logs
    if UPLOAD_LOG_FILE.exists():
        UPLOAD_LOG_FILE.unlink()
    if ERROR_LOG_FILE.exists():
        ERROR_LOG_FILE.unlink()
    
    # Create checkpoint file for resume capability
    checkpoint_file = Path("upload_checkpoint.txt")
    processed_files = set()
    
    # Load existing checkpoint if it exists
    if checkpoint_file.exists():
        try:
            with open(checkpoint_file, 'r') as f:
                processed_files = set(line.strip() for line in f if line.strip())
            print(f"📋 Resuming upload: {len(processed_files)} files already processed")
        except Exception:
            processed_files = set()
    
    # Filter out already processed files
    remaining_files = [f for f in all_files if str(f) not in processed_files]
    if processed_files:
        print(f"📋 Skipping {len(processed_files)} already processed files")
        print(f"📤 Uploading remaining {len(remaining_files)} files...")
    
    with tqdm(remaining_files, desc="Uploading", unit="file") as pbar:
        for i, file_path in enumerate(pbar):
            status, message = upload_file(server, api_key, file_path, existing_assets, skip_existing, session)
            
            # Update counters
            if status == "success":
                success_count += 1
            elif status == "error":
                error_count += 1
                # Log errors
                with open(ERROR_LOG_FILE, "a") as log:
                    log.write(f"ERROR: {file_path}\n")
                    log.write(f"  Message: {message}\n")
                    log.write(f"  Time: {datetime.now().isoformat()}\n\n")
            elif status == "skipped":
                skipped_count += 1
            elif status == "duplicate":
                duplicate_count += 1

            
            # Log all results
            with open(UPLOAD_LOG_FILE, "a") as log:
                log.write(f"{status.upper()}: {file_path}\n")
                log.write(f"  Message: {message}\n")
                log.write(f"  Time: {datetime.now().isoformat()}\n\n")
            
            # Add to checkpoint file
            with open(checkpoint_file, "a") as checkpoint:
                checkpoint.write(f"{file_path}\n")
            
            # Verbose output
            if verbose:
                tqdm.write(f"  {status.upper()}: {file_path.name} - {message}")
            
            # Rate limiting and batch processing
            if status == "error" and "Connection" in message:
                # If we get connection errors, slow down more aggressively
                import time
                time.sleep(2)
            elif batch_size > 0 and i > 0 and i % batch_size == 0:
                # Batch processing: pause between batches
                import time
                print(f"\n⏸️  Batch completed ({i} files processed). Pausing 5 seconds...")
                time.sleep(5)
            elif i > 0 and i % 50 == 0:
                # Every 50 files, give server a brief rest
                import time
                time.sleep(1)
            
            # Update progress bar with file size info
            file_size_mb = file_path.stat().st_size / (1024 * 1024)
            pbar.set_postfix({
                "Success": success_count,
                "Errors": error_count,
                "Skipped": skipped_count,
                "Duplicates": duplicate_count,
                "Size": f"{file_size_mb:.1f}MB"
            })
    
    # Final summary
    print("\n📊 UPLOAD SUMMARY:")
    print("=" * 50)
    print(f"✅ Successful uploads: {success_count}")
    print(f"❌ Failed uploads: {error_count}")
    print(f"⏭️  Skipped (existing): {skipped_count}")
    print(f"🔄 Duplicates detected: {duplicate_count}")
    print(f"📁 Total files processed: {len(all_files)}")
    
    success_rate = (success_count / len(all_files) * 100) if all_files else 0
    print(f"📈 Success rate: {success_rate:.1f}%")
    
    print(f"\n📝 Logs written to:")
    print(f"  All results: {UPLOAD_LOG_FILE}")
    if error_count > 0:
        print(f"  Errors only: {ERROR_LOG_FILE}")
    
    if error_count > 0:
        print(f"\n⚠️  {error_count} files failed to upload. Check {ERROR_LOG_FILE} for details.")
        print(f"💡 To resume upload, run the same command again (will skip completed files)")
    else:
        # Clean up checkpoint file on successful completion
        if checkpoint_file.exists():
            checkpoint_file.unlink()
            print(f"✅ Upload completed successfully - checkpoint file cleaned up")
    
    return success_count, error_count, skipped_count, duplicate_count

def upload_by_folders(base_directory, server, api_key, dry_run=False, skip_existing=False, verbose=False, test_count=None, batch_size=0, max_connections=5):
    """Upload files by processing subfolders one at a time alphabetically"""
    
    base_path = Path(base_directory)
    
    # Find all subdirectories
    subdirs = [d for d in base_path.iterdir() if d.is_dir() and not d.name.startswith('.')]
    
    if not subdirs:
        print(f"📁 No subdirectories found in {base_directory}")
        print(f"🔄 Processing as single directory...")
        return upload_directory(base_directory, server, api_key, dry_run, skip_existing, verbose, test_count, batch_size, max_connections)
    
    # Sort alphabetically
    subdirs = sorted(subdirs, key=lambda x: x.name)
    
    print(f"📁 FOLDER-BY-FOLDER UPLOAD MODE")
    print(f"================================")
    print(f"📂 Base directory: {base_directory}")
    print(f"📋 Found {len(subdirs)} subdirectories: {[d.name for d in subdirs]}")
    if batch_size > 0:
        print(f"📦 Batch size: {batch_size} files per batch")
    print(f"🔗 Max connections: {max_connections}")
    print()
    
    # Track overall statistics
    total_success = 0
    total_errors = 0
    total_skipped = 0
    total_duplicates = 0
    folder_results = []
    
    for i, folder in enumerate(subdirs, 1):
        print(f"📁 PROCESSING FOLDER {i}/{len(subdirs)}: {folder.name}")
        print(f"=" * 60)
        
        try:
            # Process this folder
            success, errors, skipped, duplicates = upload_directory(
                str(folder), server, api_key, dry_run, skip_existing, 
                verbose, test_count, batch_size, max_connections
            )
            
            # Track results
            total_success += success
            total_errors += errors
            total_skipped += skipped
            total_duplicates += duplicates
            
            folder_results.append({
                'folder': folder.name,
                'success': success,
                'errors': errors,
                'skipped': skipped,
                'duplicates': duplicates,
                'total': success + errors + skipped + duplicates
            })
            
            print(f"✅ {folder.name} completed: {success} success, {errors} errors, {skipped} skipped, {duplicates} duplicates")
            
        except Exception as e:
            print(f"❌ Error processing {folder.name}: {e}")
            folder_results.append({
                'folder': folder.name,
                'success': 0,
                'errors': 0,
                'skipped': 0,
                'duplicates': 0,
                'total': 0,
                'error': str(e)
            })
        
        # Pause between folders (except for the last one)
        if i < len(subdirs):
            print(f"\n⏸️  Folder {folder.name} completed. Pausing 3 seconds before next folder...")
            import time
            time.sleep(3)
            print()
    
    # Print comprehensive summary
    print(f"\n🎯 FOLDER-BY-FOLDER UPLOAD SUMMARY")
    print(f"=" * 70)
    print(f"{'Folder':<12} {'Total':<8} {'Success':<8} {'Errors':<8} {'Skipped':<8} {'Duplicates':<10}")
    print(f"-" * 70)
    
    for result in folder_results:
        if 'error' in result:
            print(f"{result['folder']:<12} {'ERROR':<8} {'N/A':<8} {'N/A':<8} {'N/A':<8} {'N/A':<10}")
        else:
            print(f"{result['folder']:<12} {result['total']:<8} {result['success']:<8} "
                  f"{result['errors']:<8} {result['skipped']:<8} {result['duplicates']:<10}")
    
    print(f"-" * 70)
    total_files = total_success + total_errors + total_skipped + total_duplicates
    print(f"{'TOTAL':<12} {total_files:<8} {total_success:<8} {total_errors:<8} {total_skipped:<8} {total_duplicates:<10}")
    
    # Overall statistics
    success_rate = (total_success / total_files * 100) if total_files > 0 else 0
    print(f"\n📊 OVERALL STATISTICS:")
    print(f"📁 Folders processed: {len(subdirs)}")
    print(f"📄 Total files: {total_files:,}")
    print(f"✅ Successful uploads: {total_success:,}")
    print(f"❌ Failed uploads: {total_errors:,}")
    print(f"⏭️  Skipped (existing): {total_skipped:,}")
    print(f"🔄 Duplicates detected: {total_duplicates:,}")
    print(f"📈 Success rate: {success_rate:.1f}%")
    
    # Log file information
    print(f"\n📝 Logs written to:")
    print(f"  All results: upload_results.log")
    if total_errors > 0:
        print(f"  Errors only: upload_errors.log")
        print(f"\n⚠️  {total_errors} files failed to upload. Check upload_errors.log for details.")
        print(f"💡 To resume upload, run the same command again (will skip completed files)")
    else:
        print(f"✅ All uploads completed successfully!")
    
    return total_success, total_errors, total_skipped, total_duplicates

def main():
    parser = argparse.ArgumentParser(description="Upload images and videos to Immich")
    parser.add_argument("directory", help="Directory containing files to upload")
    parser.add_argument("--by-folder", action="store_true", help="Process subfolders one at a time (e.g., 2015, 2016, 2017...)")
    parser.add_argument("--skip-existing", action="store_true", help="Skip files that already exist in Immich (compares checksums)")
    parser.add_argument("--max-connections", type=int, default=5, help="Maximum concurrent connections to server (default: 5)")
    parser.add_argument("--batch-size", type=int, default=0, help="Upload in batches of N files with pauses (0 = no batching)")
    parser.add_argument("--test", type=int, help="Test upload with first N files only")
    parser.add_argument("--verbose", action="store_true", help="Show detailed output for each file")
    parser.add_argument("--dry-run", action="store_true", help="Preview files without uploading")
    parser.add_argument("--debug", action="store_true", help="Show debug information including API endpoints")

    args = parser.parse_args()
    
    # Validate directory
    directory = Path(args.directory)
    if not directory.exists():
        print(f"❌ Directory {directory} does not exist")
        sys.exit(1)
    
    # Load Immich configuration
    server, api_key = load_auth()
    
    print("📤 IMMICH UPLOAD TOOL")
    print("=" * 50)
    print(f"🔗 Server: {server}")
    print(f"📁 Directory: {directory}")
    if args.dry_run:
        print("📋 Mode: DRY RUN (no files will be uploaded)")
    if args.skip_existing:
        print("⏭️  Skip existing: Enabled (will compare checksums)")
    if args.by_folder:
        print("� Moade: FOLDER-BY-FOLDER (processing subfolders alphabetically)")
    if args.batch_size > 0:
        print(f"📦 Batch size: {args.batch_size} files (with 5s pauses)")
    print(f"🔗 Max connections: {args.max_connections}")
    print()
    
    # Test connection with multiple endpoints
    print("🔗 Testing connection to Immich server...")
    connection_ok = False
    
    headers = {"x-api-key": api_key}
    test_endpoints = [
        "/api/server-info",
        "/api/server/ping", 
        "/api/asset",
        "/api/search/metadata"
    ]
    
    for endpoint in test_endpoints:
        try:
            if args.debug:
                print(f"  Testing {server}{endpoint}...")
            resp = requests.get(f"{server}{endpoint}", headers=headers)
            if args.debug:
                print(f"    Response: {resp.status_code}")
            if resp.status_code in [200, 405]:  # 405 = Method Not Allowed is OK for GET on POST endpoints
                print(f"✅ Connection successful (tested {endpoint})")
                connection_ok = True
                break
        except Exception as e:
            if args.debug:
                print(f"    Error: {e}")
            continue
    
    if not connection_ok:
        print(f"❌ Cannot connect to Immich server at {server}")
        print(f"💡 Please check:")
        print(f"   1. Server is running and accessible")
        print(f"   2. URL in ~/.config/immich/auth.yml is correct")
        print(f"   3. API key is valid")
        print(f"   4. Try accessing {server} in your browser")
        sys.exit(1)
    
    print()
    
    # Upload files
    if args.by_folder:
        upload_by_folders(directory, server, api_key, args.dry_run, args.skip_existing, args.verbose, args.test, args.batch_size, args.max_connections)
    else:
        upload_directory(directory, server, api_key, args.dry_run, args.skip_existing, args.verbose, args.test, args.batch_size, args.max_connections)

if __name__ == "__main__":
    main()