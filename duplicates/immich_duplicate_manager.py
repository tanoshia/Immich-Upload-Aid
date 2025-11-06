#!/usr/bin/env python3
"""
IMMICH DUPLICATE MANAGER
========================

Leverages Immich's built-in duplicate detection and provides a better local workflow
for reviewing and managing duplicates with visual comparison and metadata analysis.

USAGE:
  python immich_duplicate_manager.py --server http://immich.local --api-key YOUR_KEY

KEY FEATURES:
- Uses Immich's sophisticated perceptual hashing for duplicate detection
- Downloads duplicate data via Immich API
- Creates visual side-by-side comparison interface
- Shows detailed metadata comparison
- Allows manual selection of which duplicate to keep/remove
- Generates deletion scripts for local file management
- Handles duplicates across years (saved photos, re-downloads, etc.)

WORKFLOW:
1. Connects to Immich server and fetches duplicate detection results
2. Downloads thumbnails for visual comparison
3. Creates HTML interface for manual review
4. Generates deletion lists based on user selections
5. Optionally executes deletions on local filesystem

REQUIREMENTS:
- Immich server with API access
- API key configured in ~/.config/immich/auth.yml (or provided via --api-key)
- Local file paths matching Immich asset paths

EXAMPLES:
  python immich_duplicate_manager.py                                    # Uses ~/.config/immich/auth.yml
  python immich_duplicate_manager.py --output-dir my_review             # Custom output directory
  python immich_duplicate_manager.py --server http://immich.local --api-key abc123  # Override auth

SAFETY FEATURES:
- Review-only mode by default
- Visual confirmation before any deletions
- Backup recommendations before execution
- Detailed logging of all actions
"""

import requests
import json
import os
import sys
from pathlib import Path
from datetime import datetime
import argparse
from urllib.parse import urljoin
import base64
from tqdm import tqdm
import yaml
import logging

# Configuration
AUTH_FILE = Path.home() / ".config" / "immich" / "auth.yml"

# Setup logging
def setup_logging(log_file="duplicate_manager.log"):
    """Setup logging to file with minimal console output"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file),
            logging.StreamHandler(sys.stdout)
        ]
    )
    
    # Reduce console verbosity - only show warnings and errors on console
    console_handler = logging.getLogger().handlers[1]  # StreamHandler
    console_handler.setLevel(logging.WARNING)

def load_auth():
    """Load Immich server URL and API key from ~/.config/immich/auth.yml"""
    try:
        with open(AUTH_FILE, "r") as f:
            cfg = yaml.safe_load(f)
        return cfg["url"], cfg["key"]
    except Exception as e:
        print(f"❌ Error loading auth config from {AUTH_FILE}: {e}")
        print("Make sure the file exists with 'url' and 'key' fields")
        print("Example auth.yml content:")
        print("url: http://your-immich-server:2283")
        print("key: your-api-key-here")
        sys.exit(1)

class ImmichDuplicateManager:
    def __init__(self, server_url, api_key):
        self.server_url = server_url.rstrip('/')
        self.api_key = api_key
        self.session = requests.Session()
        self.session.headers.update({
            'X-API-Key': api_key,
            'Content-Type': 'application/json'
        })
        # Set reasonable timeouts to prevent hanging
        self.session.timeout = (10, 30)  # (connect_timeout, read_timeout)
        
    def test_connection(self):
        """Test connection to Immich server"""
        try:
            response = self.session.get(f"{self.server_url}/api/server/ping")
            if response.status_code == 200:
                result = response.json()
                if result.get("res") == "pong":
                    print("✅ Connected to Immich server")
                    return True
                else:
                    print(f"❌ Unexpected response: {result}")
                    return False
            else:
                print(f"❌ Server responded with status {response.status_code}")
                return False
        except Exception as e:
            print(f"❌ Failed to connect to Immich server: {e}")
            return False
    
    def get_duplicates(self):
        """Fetch duplicate detection results from Immich"""
        print("🔍 Fetching duplicate detection results from Immich...")
        
        try:
            # Get duplicate assets
            response = self.session.get(f"{self.server_url}/api/duplicates")
            
            if response.status_code != 200:
                print(f"❌ Failed to fetch duplicates: {response.status_code}")
                logging.error(f"Failed to fetch duplicates: {response.status_code}")
                return []
            
            duplicates_data = response.json()
            print(f"📎 Found {len(duplicates_data)} duplicate groups")
            logging.info(f"Found {len(duplicates_data)} duplicate groups")
            
            # Log structure of first group for debugging
            if duplicates_data:
                logging.info(f"Sample group structure: {duplicates_data[0]}")
            
            return duplicates_data
            
        except Exception as e:
            print(f"❌ Error fetching duplicates: {e}")
            logging.error(f"Error fetching duplicates: {e}")
            return []
    
    def get_asset_info(self, asset_id):
        """Get detailed asset information"""
        try:
            response = self.session.get(f"{self.server_url}/api/assets/{asset_id}")
            if response.status_code == 200:
                return response.json()
            else:
                # Log failures but don't spam console
                if not hasattr(self, '_asset_failures'):
                    self._asset_failures = 0
                self._asset_failures += 1
                logging.warning(f"Asset info failed for {asset_id}: {response.status_code}")
                return None
        except Exception as e:
            if not hasattr(self, '_asset_exceptions'):
                self._asset_exceptions = 0
            self._asset_exceptions += 1
            logging.warning(f"Asset info exception for {asset_id}: {e}")
            return None
    
    def get_asset_thumbnail(self, asset_id, size="preview", timeout=10):
        """Download asset thumbnail with timeout"""
        try:
            response = self.session.get(
                f"{self.server_url}/api/assets/{asset_id}/thumbnail",
                params={"size": size},
                timeout=timeout
            )
            if response.status_code == 200:
                return response.content
            return None
        except Exception as e:
            logging.warning(f"Thumbnail download failed for {asset_id}: {e}")
            return None
    
    def analyze_duplicates(self, duplicates_data):
        """Analyze duplicate groups and enrich with metadata"""
        print("🧮 Analyzing duplicate groups...")
        
        analyzed_groups = []
        skipped_no_assets = 0
        skipped_no_info = 0
        skipped_insufficient_assets = 0
        
        with tqdm(duplicates_data, desc="Analyzing groups", unit="group") as pbar:
            for group in pbar:
                if len(group.get('assets', [])) < 2:
                    skipped_no_assets += 1
                    continue
                
                analyzed_group = {
                    'id': group.get('duplicateId'),  # Use duplicateId from the group
                    'assets': []
                }
                
                for asset in group.get('assets', []):
                    # Extract asset ID - the asset is already the full asset object
                    asset_id = asset.get('id')
                    if not asset_id:
                        logging.warning(f"Asset missing ID: {asset}")
                        skipped_no_info += 1
                        continue
                    
                    # Use the asset data we already have instead of making another API call
                    asset_info = asset
                    
                    # Enrich with local file analysis if path exists
                    local_path = self.get_local_path(asset_info)
                    
                    asset_data = {
                        'id': asset_id,
                        'info': asset_info,
                        'local_path': local_path,
                        'file_size': asset_info.get('exifInfo', {}).get('fileSizeInByte', 0),
                        'created_at': asset_info.get('fileCreatedAt'),
                        'modified_at': asset_info.get('fileModifiedAt'),
                        'uploaded_at': asset_info.get('createdAt'),  # When uploaded to Immich
                        'photo_taken_at': asset_info.get('exifInfo', {}).get('dateTimeOriginal'),  # Original photo date
                        'camera_make': asset_info.get('exifInfo', {}).get('make'),
                        'camera_model': asset_info.get('exifInfo', {}).get('model'),
                        'resolution': f"{asset_info.get('exifInfo', {}).get('exifImageWidth', 0)}x{asset_info.get('exifInfo', {}).get('exifImageHeight', 0)}",
                        'has_gps': bool(asset_info.get('exifInfo', {}).get('latitude')),
                        'metadata_score': self.calculate_metadata_richness(asset_info)
                    }
                    
                    analyzed_group['assets'].append(asset_data)
                
                if len(analyzed_group['assets']) >= 2:
                    analyzed_groups.append(analyzed_group)
                else:
                    skipped_insufficient_assets += 1
        
        print(f"📊 Analyzed {len(analyzed_groups)} duplicate groups")
        if skipped_no_assets > 0:
            print(f"⚠️  Skipped {skipped_no_assets} groups with < 2 assets")
        if skipped_no_info > 0:
            print(f"⚠️  Skipped {skipped_no_info} assets with no info")
        if skipped_insufficient_assets > 0:
            print(f"⚠️  Skipped {skipped_insufficient_assets} groups with insufficient valid assets")
        
        logging.info(f"Analyzed {len(analyzed_groups)} duplicate groups, skipped {skipped_no_assets + skipped_no_info + skipped_insufficient_assets} groups/assets")
        return analyzed_groups
    
    def get_local_path(self, asset_info):
        """Try to determine local file path from Immich asset info"""
        # This would need to be customized based on your file organization
        # For now, return the original path if available
        return asset_info.get('originalPath', '')
    
    def calculate_metadata_richness(self, asset_info):
        """Calculate how rich the metadata is for an asset"""
        score = 0
        exif = asset_info.get('exifInfo', {})
        
        # Basic EXIF data
        if exif.get('make'): score += 10
        if exif.get('model'): score += 10
        if exif.get('dateTimeOriginal'): score += 15
        if exif.get('exposureTime'): score += 5
        if exif.get('fNumber'): score += 5
        if exif.get('iso'): score += 5
        if exif.get('focalLength'): score += 5
        
        # GPS data
        if exif.get('latitude'): score += 10
        if exif.get('longitude'): score += 10
        
        # File info
        if asset_info.get('fileCreatedAt'): score += 5
        if asset_info.get('checksum'): score += 5
        
        return score
    
    def format_date(self, date_str):
        """Format date string to MMM DD YYYY HH:MM:SS format"""
        if not date_str:
            return 'Unknown'
        
        try:
            from datetime import datetime
            # Parse ISO format date
            if 'T' in date_str:
                dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
            else:
                dt = datetime.fromisoformat(date_str)
            
            # Format as MMM DD YYYY HH:MM:SS
            return dt.strftime('%b %d %Y %H:%M:%S')
        except:
            # Fallback to original string if parsing fails
            return date_str[:19] if len(date_str) > 19 else date_str
    
    def normalize_resolution(self, resolution_str, orientation):
        """Normalize resolution to account for orientation metadata"""
        if not resolution_str or 'x' not in resolution_str:
            return resolution_str
        
        try:
            width, height = map(int, resolution_str.split('x'))
            
            # EXIF orientation values that indicate rotation:
            # 1 = Normal (0°)
            # 3 = Upside down (180°) 
            # 6 = Rotated 90° CW
            # 8 = Rotated 90° CCW
            # 2, 4, 5, 7 = Mirrored versions
            
            orientation_str = str(orientation).strip()
            
            # If orientation indicates 90° rotation (6 or 8), swap dimensions for comparison
            if orientation_str in ['6', '8']:
                width, height = height, width
            
            # Always return in consistent order (larger dimension first) for comparison
            return f"{max(width, height)}x{min(width, height)}"
            
        except (ValueError, AttributeError):
            return resolution_str
    
    def get_asset_metadata_for_comparison(self, asset):
        """Extract all metadata fields for comparison"""
        info = asset.get('info', {})
        exif = info.get('exifInfo', {})
        orientation = exif.get('orientation', '')
        
        return {
            'filename': Path(asset.get('local_path', '')).name,
            'file_size': asset['file_size'],
            'photo_taken': self.format_date(asset.get('photo_taken_at')),
            'uploaded': self.format_date(asset.get('uploaded_at')),
            'file_created': self.format_date(asset.get('created_at')),
            'resolution': asset['resolution'],  # Keep original for display
            'normalized_resolution': self.normalize_resolution(asset['resolution'], orientation),  # For comparison
            'camera_make': asset.get('camera_make') or '',
            'camera_model': asset.get('camera_model') or '',
            'lens_model': exif.get('lensModel') or '',
            'f_number': exif.get('fNumber') or '',
            'focal_length': exif.get('focalLength') or '',
            'iso': exif.get('iso') or '',
            'exposure_time': exif.get('exposureTime') or '',
            'orientation': orientation,
            'has_gps': 'Yes' if asset['has_gps'] else 'No',
            'latitude': exif.get('latitude') or '',
            'longitude': exif.get('longitude') or '',
            'city': exif.get('city') or '',
            'state': exif.get('state') or '',
            'country': exif.get('country') or '',
            'description': exif.get('description') or '',
            'rating': exif.get('rating') or '',
            'metadata_score': asset['metadata_score'],
            'checksum': info.get('checksum', ''),
            'mime_type': info.get('originalMimeType', ''),
            'device_id': info.get('deviceId', ''),
            'is_favorite': 'Yes' if info.get('isFavorite') else 'No',
            'is_archived': 'Yes' if info.get('isArchived') else 'No'
        }
    
    def find_metadata_differences(self, assets_metadata):
        """Find which metadata fields differ between assets"""
        if len(assets_metadata) < 2:
            return set()
        
        differences = set()
        first_asset = assets_metadata[0]
        
        for field in first_asset.keys():
            # Skip internal comparison fields
            if field == 'normalized_resolution':
                continue
                
            values = [asset.get(field, '') for asset in assets_metadata]
            # Convert to strings for comparison and remove empty values for comparison
            str_values = [str(v).strip() for v in values if str(v).strip()]
            
            # Skip checksum - it will always be different for duplicates
            if field == 'checksum':
                continue
            
            # Skip orientation unless it's a meaningful visual difference
            # (Many duplicates have different orientation metadata but look identical)
            if field == 'orientation':
                orientations = [str(asset.get('orientation', '')).strip() for asset in assets_metadata]
                unique_orientations = set(orientations)
                # Only show orientation differences if they involve actual rotation (6, 8)
                # Skip minor metadata differences (1 vs empty, etc.)
                meaningful_orientations = {'6', '8'}  # 90° rotations
                if not any(o in meaningful_orientations for o in unique_orientations):
                    continue
                
            # Special handling for resolution - use normalized version for comparison
            if field == 'resolution':
                normalized_values = [asset.get('normalized_resolution', '') for asset in assets_metadata]
                normalized_str_values = [str(v).strip() for v in normalized_values if str(v).strip()]
                
                # Only consider it a difference if normalized resolutions differ
                if len(set(normalized_str_values)) > 1:
                    differences.add(field)
                # If normalized resolutions are same but orientations differ, note orientation difference
                elif len(set(str_values)) > 1:
                    # Check if this is just an orientation difference
                    orientations = [str(asset.get('orientation', '')).strip() for asset in assets_metadata]
                    if len(set(orientations)) > 1:
                        differences.add('orientation')
            else:
                # Standard comparison for other fields
                if len(set(str_values)) > 1:
                    differences.add(field)
        
        return differences
    
    def get_difference_html(self, field, metadata, assets_metadata, is_recent_duplicate=False):
        """Generate HTML for a difference, highlighting only the differing part"""
        field_name = field.replace('_', ' ').title()
        current_value = metadata[field]
        
        # Get all values for this field across assets
        all_values = [asset.get(field, '') for asset in assets_metadata]
        
        if field == 'uploaded':
            # For upload dates, highlight the time portion if dates are same
            date_parts = []
            time_parts = []
            for val in all_values:
                if val and len(str(val)) > 10:
                    parts = str(val).split(' ')
                    if len(parts) >= 2:
                        date_parts.append(parts[0] + ' ' + parts[1] + ' ' + parts[2])  # "Mar 31 2023"
                        time_parts.append(parts[3])  # "20:30:01"
                    else:
                        date_parts.append(str(val))
                        time_parts.append('')
            
            # If dates are the same but times differ, highlight only time
            if len(set(date_parts)) == 1 and len(set(time_parts)) > 1:
                date_part = date_parts[0] if date_parts[0] else ''
                current_time = time_parts[assets_metadata.index(metadata)] if time_parts else ''
                return f'<strong>{field_name}:</strong> {date_part} <span class="{"date-recent" if is_recent_duplicate else ""}" style="background: #fff3cd; padding: 1px 3px; border-radius: 2px;">{current_time}</span>'
            else:
                return f'<strong>{field_name}:</strong> <span class="{"date-recent" if is_recent_duplicate else ""}">{current_value}</span>'
        
        elif field == 'orientation':
            # Show orientation with explanation
            orientation_map = {
                '1': 'Normal (0°)',
                '3': 'Upside down (180°)',
                '6': 'Rotated 90° CW',
                '8': 'Rotated 90° CCW',
                '2': 'Mirrored horizontal',
                '4': 'Mirrored vertical',
                '5': 'Mirrored + 90° CCW',
                '7': 'Mirrored + 90° CW'
            }
            orientation_desc = orientation_map.get(str(current_value).strip(), f"Value {current_value}")
            return f'<strong>{field_name}:</strong> <span style="background: #fff3cd; padding: 1px 3px; border-radius: 2px;">{orientation_desc}</span>'
        
        elif field == 'resolution':
            # Check if this is just an orientation difference
            normalized_resolutions = [asset.get('normalized_resolution', '') for asset in assets_metadata]
            if len(set(normalized_resolutions)) == 1:
                # Same normalized resolution, just orientation difference - show with note
                return f'<strong>{field_name}:</strong> {current_value} <em>(orientation difference only)</em>'
            else:
                # Actual resolution difference - highlight the resolution
                return f'<strong>{field_name}:</strong> <span style="background: #fff3cd; padding: 1px 3px; border-radius: 2px;">{current_value}</span>'
        
        else:
            # For other fields, highlight the entire value
            return f'<strong>{field_name}:</strong> <span style="background: #fff3cd; padding: 1px 3px; border-radius: 2px;">{current_value}</span>'
    
    def create_review_interface(self, analyzed_groups, output_dir="duplicate_review", max_thumbnails=500, live_thumbnails=False):
        """Create HTML interface for reviewing duplicates"""
        print(f"🎨 Creating review interface in {output_dir}/...")
        
        output_path = Path(output_dir)
        output_path.mkdir(exist_ok=True)
        
        # Download thumbnails with limits and better error handling
        thumbnails_dir = output_path / "thumbnails"
        thumbnails_dir.mkdir(exist_ok=True)
        
        # Calculate how many groups to process based on max_thumbnails
        if max_thumbnails > 0:
            # Estimate 2 assets per group on average, so max_thumbnails/2 groups
            max_groups = max(1, max_thumbnails // 2)
            groups_to_process = min(len(analyzed_groups), max_groups)
            total_assets_to_download = sum(len(group['assets']) for group in analyzed_groups[:groups_to_process])
        else:
            groups_to_process = 0
            total_assets_to_download = 0
        
        print(f"📸 Downloading thumbnails for {total_assets_to_download} assets from {groups_to_process} groups...")
        
        downloaded = 0
        failed = 0
        thumbnail_data_urls = {}  # Store base64 data URLs
        
        if max_thumbnails > 0:
            with tqdm(total=total_assets_to_download, desc="Downloading thumbnails") as pbar:
                for i, group in enumerate(analyzed_groups[:groups_to_process]):
                    for asset in group['assets']:
                        thumbnail_path = thumbnails_dir / f"{asset['id']}.jpg"
                        thumbnail_data = None
                        
                        if not thumbnail_path.exists():
                            thumbnail_data = self.get_asset_thumbnail(asset['id'], timeout=5)
                            if thumbnail_data:
                                try:
                                    with open(thumbnail_path, 'wb') as f:
                                        f.write(thumbnail_data)
                                    downloaded += 1
                                except Exception as e:
                                    logging.warning(f"Failed to save thumbnail for {asset['id']}: {e}")
                                    failed += 1
                            else:
                                failed += 1
                        else:
                            # Read existing thumbnail
                            try:
                                with open(thumbnail_path, 'rb') as f:
                                    thumbnail_data = f.read()
                                downloaded += 1
                            except Exception as e:
                                logging.warning(f"Failed to read existing thumbnail for {asset['id']}: {e}")
                                failed += 1
                        
                        # Convert to base64 data URL for embedding in HTML
                        if thumbnail_data:
                            import base64
                            base64_data = base64.b64encode(thumbnail_data).decode('utf-8')
                            thumbnail_data_urls[asset['id']] = f"data:image/jpeg;base64,{base64_data}"
                        
                        pbar.update(1)
        
        print(f"✅ Downloaded {downloaded} thumbnails, {failed} failed")
        
        # Generate HTML interface with embedded thumbnails
        html_content = self.generate_html_interface(analyzed_groups, thumbnail_data_urls)
        
        html_path = output_path / "duplicate_review.html"
        with open(html_path, 'w') as f:
            f.write(html_content)
        
        # Generate JavaScript for interaction
        js_content = self.generate_javascript()
        js_path = output_path / "review.js"
        with open(js_path, 'w') as f:
            f.write(js_content)
        
        # Save data for processing
        data_path = output_path / "duplicates_data.json"
        with open(data_path, 'w') as f:
            json.dump(analyzed_groups, f, indent=2, default=str)
        
        print(f"✅ Review interface created: {html_path}")
        
        # Create a simple HTTP server script for live thumbnails
        if live_thumbnails:
            server_script = self.create_local_server_script(output_path, self.server_url, self.api_key)
            print(f"🌐 Live thumbnails mode detected!")
            print(f"📊 To view with images, run: python {server_script}")
            print(f"   Then open: http://localhost:8000")
        else:
            print(f"📊 Open {html_path} in your browser to review duplicates")
        
        return output_path
    
    def generate_html_interface(self, analyzed_groups, thumbnail_data_urls=None):
        """Generate HTML for duplicate review interface"""
        if thumbnail_data_urls is None:
            thumbnail_data_urls = {}
        html = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Immich Duplicate Review</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }
        .header { background: white; padding: 20px; border-radius: 8px; margin-bottom: 20px; }
        .duplicate-group { background: white; margin-bottom: 20px; border-radius: 8px; padding: 20px; }
        .assets-container { display: flex; gap: 20px; flex-wrap: wrap; }
        .asset { border: 2px solid #ddd; border-radius: 8px; padding: 15px; flex: 1; min-width: 400px; position: relative; display: flex; gap: 15px; }
        .asset.selected { border-color: #4CAF50; background: #f0fff0; }
        .asset.to-delete { border-color: #f44336; background: #fff0f0; }
        .asset-thumbnail { flex-shrink: 0; width: 150px; }
        .asset img { width: 150px; height: 150px; object-fit: cover; border-radius: 4px; cursor: pointer; transition: opacity 0.3s ease; }
        .asset img:hover { opacity: 0.8; }
        .asset img.lazy-load { background: #f0f0f0; }
        .asset-content { flex: 1; display: flex; flex-direction: column; }
        .metadata { margin-top: 10px; font-size: 12px; }
        .metadata-row { display: flex; justify-content: space-between; margin: 2px 0; }
        .buttons { margin-top: 15px; }
        .btn { padding: 8px 16px; margin: 5px; border: none; border-radius: 4px; cursor: pointer; }
        .btn-keep { background: #4CAF50; color: white; }
        .btn-delete { background: #f44336; color: white; }
        .btn-reset { background: #2196F3; color: white; }
        .btn-zoom { background: #FF9800; color: white; font-size: 11px; padding: 4px 8px; }
        .summary { position: fixed; top: 20px; right: 20px; background: white; padding: 15px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        .progress { margin: 10px 0; }
        
        /* Modal for zoomed images */
        .modal { display: none; position: fixed; z-index: 1000; left: 0; top: 0; width: 100%; height: 100%; background-color: rgba(0,0,0,0.9); }
        .modal-content { position: relative; margin: auto; padding: 20px; width: 90%; height: 90%; display: flex; align-items: center; justify-content: center; }
        .modal img { max-width: 100%; max-height: 100%; object-fit: contain; }
        .close { position: absolute; top: 15px; right: 35px; color: #f1f1f1; font-size: 40px; font-weight: bold; cursor: pointer; }
        .close:hover { color: #bbb; }
        .nav-btn { position: absolute; top: 50%; color: #f1f1f1; font-size: 30px; font-weight: bold; cursor: pointer; background: rgba(0,0,0,0.5); padding: 10px 15px; border-radius: 5px; }
        .nav-btn:hover { background: rgba(0,0,0,0.8); }
        .prev { left: 20px; }
        .next { right: 20px; }
        .modal-info { position: absolute; bottom: 80px; left: 20px; color: black; background: rgba(255,255,255,0.95); padding: 10px; border-radius: 5px; max-width: 400px; border: 1px solid #ddd; }
        .modal-buttons { position: absolute; bottom: 20px; left: 20px; display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: 1fr 1fr; gap: 10px; width: 220px; }
        .modal-buttons .btn { margin: 0; padding: 8px 12px; font-size: 12px; }
        .btn-keep-both { background: #2196F3; color: white; }
        .btn-delete-both { background: #B71C1C; color: white; }
        
        /* Date highlighting */
        .date-recent { color: #f44336; font-weight: bold; }
        .date-original { color: #4CAF50; }
        
        /* Metadata highlighting */
        .metadata-always { background: #f8f9fa; border-left: 3px solid #007bff; padding: 2px 5px; margin: 2px 0; }
        .metadata-different { background: #fff3cd; border-left: 3px solid #ffc107; padding: 2px 5px; margin: 2px 0; font-weight: bold; }
        .metadata-same { color: #6c757d; font-size: 11px; padding: 1px 5px; margin: 1px 0; }
        .metadata-section { margin: 10px 0; }
        .metadata-section h4 { margin: 5px 0; font-size: 13px; color: #495057; }
    </style>
</head>
<body>
    <div class="header">
        <h1>🔍 Immich Duplicate Review</h1>
        <p>Review each duplicate group and select which files to keep or delete.</p>
        <div class="summary" id="summary">
            <h3>Progress</h3>
            <div id="progress-info">Groups reviewed: 0 / """ + str(len(analyzed_groups)) + """</div>
            <button class="btn btn-keep" onclick="exportDecisions()">Export Decisions</button>
        </div>
    </div>
"""
        
        for i, group in enumerate(analyzed_groups):
            html += f"""
    <div class="duplicate-group" id="group-{i}">
        <h2>Duplicate Group {i + 1}</h2>
        <div class="assets-container">
"""
            
            # Get metadata for all assets in this group
            assets_metadata = [self.get_asset_metadata_for_comparison(asset) for asset in group['assets']]
            differences = self.find_metadata_differences(assets_metadata)
            
            for j, asset in enumerate(group['assets']):
                metadata = assets_metadata[j]
                
                # Determine if this is a recent duplicate
                is_recent_duplicate = False
                try:
                    if asset.get('photo_taken_at') and asset.get('uploaded_at'):
                        from datetime import datetime
                        photo_dt = datetime.fromisoformat(asset.get('photo_taken_at').replace('Z', '+00:00'))
                        upload_dt = datetime.fromisoformat(asset.get('uploaded_at').replace('Z', '+00:00'))
                        if (upload_dt - photo_dt).days > 30:
                            is_recent_duplicate = True
                except:
                    pass
                
                # Get thumbnail source - use base64 if available, otherwise local proxy URL
                if asset['id'] in thumbnail_data_urls:
                    thumbnail_src = thumbnail_data_urls[asset['id']]
                else:
                    # Use local proxy URL that will be handled by the Python server
                    thumbnail_src = f"/api/assets/{asset['id']}/thumbnail?size=preview"
                
                # For live thumbnails, use lazy loading with data-src
                if asset['id'] not in thumbnail_data_urls:
                    # Lazy loading - image will be loaded when it comes into viewport
                    img_html = f'''<img data-src="{thumbnail_src}" alt="Asset {asset['id']}" 
                         onclick="openModal({i}, {j}); event.stopPropagation();"
                         src="data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMTUwIiBoZWlnaHQ9IjE1MCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48cmVjdCB3aWR0aD0iMTAwJSIgaGVpZ2h0PSIxMDAlIiBmaWxsPSIjZjBmMGYwIi8+PHRleHQgeD0iNTAlIiB5PSI1MCUiIGZvbnQtZmFtaWx5PSJBcmlhbCIgZm9udC1zaXplPSIxMiIgZmlsbD0iIzk5OSIgdGV4dC1hbmNob3I9Im1pZGRsZSIgZHk9Ii4zZW0iPkxvYWRpbmcuLi48L3RleHQ+PC9zdmc+" 
                         class="lazy-load">'''
                else:
                    # Base64 embedded - load immediately
                    img_html = f'''<img src="{thumbnail_src}" alt="Asset {asset['id']}" 
                         onclick="openModal({i}, {j}); event.stopPropagation();">'''
                
                html += f"""
            <div class="asset" id="asset-{i}-{j}" onclick="selectAsset({i}, {j})">
                <div class="asset-thumbnail">
                    {img_html}
                </div>
                
                <div class="asset-content">
                    <!-- Always show these core fields -->
                    <div class="metadata-section">
                        <div class="metadata-always"><strong>File:</strong> {metadata['filename']}</div>
                        <div class="metadata-always"><strong>Size:</strong> {metadata['file_size']:,} bytes</div>
                        <div class="metadata-always"><strong>Photo Taken:</strong> <span class="date-original">{metadata['photo_taken']}</span></div>
                    </div>
                    
                    <!-- Only show differing metadata -->"""
                
                if differences:
                    html += """
                    <div class="metadata-section">
                        <h4>🔍 Differences:</h4>"""
                    
                    # Show differences in a logical order (checksum excluded as it's always different)
                    diff_order = ['uploaded', 'file_created', 'resolution', 'camera_make', 'camera_model', 
                                'lens_model', 'f_number', 'focal_length', 'iso', 'exposure_time', 'orientation',
                                'has_gps', 'latitude', 'longitude', 'city', 'state', 'country', 
                                'description', 'rating', 'metadata_score', 'mime_type', 
                                'device_id', 'is_favorite', 'is_archived']
                    
                    for field in diff_order:
                        if field in differences and metadata[field]:
                            difference_html = self.get_difference_html(field, metadata, assets_metadata, is_recent_duplicate)
                            html += f"""
                        <div class="metadata-different">{difference_html}</div>"""
                    
                    html += """
                    </div>"""
                
                # Show a few key same fields if no differences (to show they're identical)
                if not differences:
                    html += """
                    <div class="metadata-section">
                        <div class="metadata-same">✓ Identical metadata</div>
                    </div>"""
                
                html += f"""
                    
                    <div class="buttons">
                        <button class="btn btn-zoom" onclick="openModal({i}, {j}); event.stopPropagation();">🔍 Zoom</button>
                        <button class="btn btn-keep" onclick="keepAsset({i}, {j}); event.stopPropagation();">Keep This</button>
                        <button class="btn btn-delete" onclick="deleteAsset({i}, {j}); event.stopPropagation();">Delete This</button>
                    </div>
                </div>
            </div>
"""
            
            html += """
        </div>
        <div style="margin-top: 15px;">
            <button class="btn btn-reset" onclick="resetGroup(""" + str(i) + """)">Reset Group</button>
        </div>
    </div>
"""
        
        html += """
    
    <!-- Modal for zoomed images -->
    <div id="imageModal" class="modal">
        <div class="modal-content">
            <span class="close" onclick="closeModal()">&times;</span>
            <span class="nav-btn prev" onclick="prevImage()">&#10094;</span>
            <span class="nav-btn next" onclick="nextImage()">&#10095;</span>
            <img id="modalImage" src="" alt="Zoomed Image">
            <div class="modal-info" id="modalInfo">
                <div id="modalMetadata"></div>
            </div>
            <div class="modal-buttons" id="modalButtons">
                <button class="btn btn-keep-both" id="modalKeepBothBtn" onclick="keepBothFromModal()">Keep Both</button>
                <button class="btn btn-delete-both" id="modalDeleteBothBtn" onclick="deleteBothFromModal()">Delete Both</button>
                <button class="btn btn-keep" id="modalKeepBtn" onclick="keepAssetFromModal()">Keep This</button>
                <button class="btn btn-delete" id="modalDeleteBtn" onclick="deleteAssetFromModal()">Delete This</button>
            </div>
        </div>
    </div>
    

    <script>
        // Lazy loading for thumbnails - loads images when they come into viewport
        document.addEventListener('DOMContentLoaded', function() {
            // Create intersection observer with generous margins for preloading
            const imageObserver = new IntersectionObserver((entries, observer) => {
                entries.forEach(entry => {
                    if (entry.isIntersecting) {
                        const img = entry.target;
                        const src = img.getAttribute('data-src');
                        
                        if (src) {
                            // Show loading state
                            img.style.opacity = '0.5';
                            
                            // Load the actual image
                            img.src = src;
                            img.onload = function() {
                                img.style.opacity = '1';
                                img.classList.remove('lazy-load');
                            };
                            img.onerror = function() {
                                img.src = 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMTUwIiBoZWlnaHQ9IjE1MCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48cmVjdCB3aWR0aD0iMTAwJSIgaGVpZ2h0PSIxMDAlIiBmaWxsPSIjZGRkIi8+PHRleHQgeD0iNTAlIiB5PSI1MCUiIGZvbnQtZmFtaWx5PSJBcmlhbCIgZm9udC1zaXplPSIxMiIgZmlsbD0iIzk5OSIgdGV4dC1hbmNob3I9Im1pZGRsZSIgZHk9Ii4zZW0iPkVycm9yPC90ZXh0Pjwvc3ZnPg==';
                                img.style.opacity = '1';
                            };
                            
                            // Remove data-src and stop observing
                            img.removeAttribute('data-src');
                            observer.unobserve(img);
                        }
                    }
                });
            }, {
                // Load images when they're within 200% of viewport (about 100 images worth)
                rootMargin: '200% 0px 200% 0px',
                threshold: 0.01
            });
            
            // Start observing all lazy-load images
            document.querySelectorAll('img.lazy-load').forEach(img => {
                imageObserver.observe(img);
            });
        });
    </script>
    <script src="review.js"></script>
</body>
</html>
"""
        return html
    
    def create_local_server_script(self, output_path, server_url, api_key):
        """Create a simple HTTP server script that proxies thumbnail requests to Immich"""
        server_script_path = output_path / "serve_with_thumbnails.py"
        
        server_script_content = f'''#!/usr/bin/env python3
"""
Simple HTTP server that serves the duplicate review interface
and proxies thumbnail requests to Immich server to avoid CORS issues.
"""

import http.server
import socketserver
import urllib.request
import urllib.parse
from pathlib import Path
import os

# Configuration
IMMICH_SERVER = "{server_url}"
API_KEY = "{api_key}"
PORT = 8000

class ImmichProxyHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/api/assets/'):
            # Proxy thumbnail requests to Immich server
            try:
                immich_url = IMMICH_SERVER + self.path
                req = urllib.request.Request(immich_url)
                req.add_header('X-API-Key', API_KEY)
                
                with urllib.request.urlopen(req) as response:
                    self.send_response(200)
                    self.send_header('Content-Type', response.headers.get('Content-Type', 'image/jpeg'))
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self.wfile.write(response.read())
            except Exception as e:
                print(f"Error proxying thumbnail: {{e}}")
                self.send_error(404, "Thumbnail not found")
        else:
            # Serve local files normally
            super().do_GET()

if __name__ == "__main__":
    # Change to the directory containing the HTML file
    os.chdir(Path(__file__).parent)
    
    with socketserver.TCPServer(("", PORT), ImmichProxyHandler) as httpd:
        print(f"🌐 Serving duplicate review interface at http://localhost:{{PORT}}")
        print(f"🔗 Proxying thumbnails from {{IMMICH_SERVER}}")
        print(f"📊 Open http://localhost:{{PORT}}/duplicate_review.html in your browser")
        print(f"⏹️  Press Ctrl+C to stop the server")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\\n🛑 Server stopped")
'''
        
        with open(server_script_path, 'w') as f:
            f.write(server_script_content)
        
        # Make the script executable
        import stat
        server_script_path.chmod(server_script_path.stat().st_mode | stat.S_IEXEC)
        
        return server_script_path
    
    def generate_javascript(self):
        """Generate JavaScript for the review interface"""
        return """
let decisions = {};
let groupsReviewed = 0;
let currentModalGroup = -1;
let currentModalAsset = -1;

function selectAsset(groupId, assetId) {
    // Visual feedback only
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    
    group.forEach(a => a.classList.remove('selected'));
    asset.classList.add('selected');
}

function keepAsset(groupId, assetId) {
    if (!decisions[groupId]) {
        decisions[groupId] = {};
        groupsReviewed++;
    }
    
    decisions[groupId][assetId] = 'keep';
    
    // Update visual state
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    group.forEach((asset, index) => {
        asset.classList.remove('selected', 'to-delete');
        if (index === assetId) {
            asset.classList.add('selected');
        } else {
            asset.classList.add('to-delete');
        }
    });
    
    updateProgress();
}

function deleteAsset(groupId, assetId) {
    if (!decisions[groupId]) {
        decisions[groupId] = {};
    }
    
    decisions[groupId][assetId] = 'delete';
    
    // Update visual state
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    asset.classList.remove('selected');
    asset.classList.add('to-delete');
    
    updateProgress();
}

function resetGroup(groupId) {
    delete decisions[groupId];
    
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    group.forEach(asset => {
        asset.classList.remove('selected', 'to-delete');
    });
    
    updateProgress();
}

function updateProgress() {
    const totalGroups = """ + "document.querySelectorAll('.duplicate-group').length" + """;
    const reviewedGroups = Object.keys(decisions).length;
    
    document.getElementById('progress-info').textContent = 
        `Groups reviewed: ${reviewedGroups} / ${totalGroups}`;
}

function exportDecisions() {
    const blob = new Blob([JSON.stringify(decisions, null, 2)], 
        { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'duplicate_decisions.json';
    a.click();
    URL.revokeObjectURL(url);
    
    alert(`Exported decisions for ${Object.keys(decisions).length} groups`);
}

// Modal functions for zoomed image comparison
function openModal(groupId, assetId) {
    currentModalGroup = groupId;
    currentModalAsset = assetId;
    
    const modal = document.getElementById('imageModal');
    const modalImage = document.getElementById('modalImage');
    const modalInfo = document.getElementById('modalMetadata');
    
    // Get the thumbnail source and convert to full size if possible
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    const img = asset.querySelector('img');
    modalImage.src = img.src;
    
    // Get metadata from the asset - exclude buttons
    const assetContent = asset.querySelector('.asset-content');
    if (assetContent) {
        // Clone the content and remove buttons
        const contentClone = assetContent.cloneNode(true);
        const buttons = contentClone.querySelector('.buttons');
        if (buttons) {
            buttons.remove();
        }
        modalInfo.innerHTML = `<h4>Asset ${assetId + 1} of Group ${groupId + 1}</h4>${contentClone.innerHTML}`;
    } else {
        modalInfo.innerHTML = `<h4>Asset ${assetId + 1} of Group ${groupId + 1}</h4><p>No metadata available</p>`;
    }
    
    modal.style.display = 'block';
}

// Modal button functions
function keepAssetFromModal() {
    if (currentModalGroup !== -1 && currentModalAsset !== -1) {
        keepAsset(currentModalGroup, currentModalAsset);
        closeModal();
    }
}

function deleteAssetFromModal() {
    if (currentModalGroup !== -1 && currentModalAsset !== -1) {
        deleteAsset(currentModalGroup, currentModalAsset);
        closeModal();
    }
}

function keepBothFromModal() {
    if (currentModalGroup !== -1) {
        // Clear any existing decisions for this group
        delete decisions[currentModalGroup];
        
        // Remove visual states from all assets in group
        const group = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
        group.forEach(asset => {
            asset.classList.remove('selected', 'to-delete');
        });
        
        updateProgress();
        closeModal();
    }
}

function deleteBothFromModal() {
    if (currentModalGroup !== -1) {
        // Mark all assets in group for deletion
        const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
        
        if (!decisions[currentModalGroup]) {
            decisions[currentModalGroup] = {};
        }
        
        groupAssets.forEach((asset, index) => {
            decisions[currentModalGroup][index] = 'delete';
            asset.classList.remove('selected');
            asset.classList.add('to-delete');
        });
        
        updateProgress();
        closeModal();
    }
}

function nextGroup() {
    if (currentModalGroup !== -1) {
        const totalGroups = document.querySelectorAll('.duplicate-group').length;
        const nextGroupId = (currentModalGroup + 1) % totalGroups;
        
        // Find first asset in next group
        const nextGroupAssets = document.querySelectorAll(`#group-${nextGroupId} .asset`);
        if (nextGroupAssets.length > 0) {
            openModal(nextGroupId, 0);
        }
    }
}

function prevGroup() {
    if (currentModalGroup !== -1) {
        const totalGroups = document.querySelectorAll('.duplicate-group').length;
        const prevGroupId = currentModalGroup === 0 ? totalGroups - 1 : currentModalGroup - 1;
        
        // Find first asset in previous group
        const prevGroupAssets = document.querySelectorAll(`#group-${prevGroupId} .asset`);
        if (prevGroupAssets.length > 0) {
            openModal(prevGroupId, 0);
        }
    }
}

function closeModal() {
    document.getElementById('imageModal').style.display = 'none';
}

function nextImage() {
    if (currentModalGroup === -1) return;
    
    const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
    const nextAsset = (currentModalAsset + 1) % groupAssets.length;
    openModal(currentModalGroup, nextAsset);
}

function prevImage() {
    if (currentModalGroup === -1) return;
    
    const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
    const prevAsset = currentModalAsset === 0 ? groupAssets.length - 1 : currentModalAsset - 1;
    openModal(currentModalGroup, prevAsset);
}

// Close modal when clicking outside the image
window.onclick = function(event) {
    const modal = document.getElementById('imageModal');
    if (event.target === modal) {
        closeModal();
    }
}

// Keyboard navigation
document.addEventListener('keydown', function(event) {
    const modal = document.getElementById('imageModal');
    if (modal.style.display === 'block') {
        switch(event.key) {
            case 'Escape':
                closeModal();
                break;
            case 'ArrowLeft':
                prevImage();
                break;
            case 'ArrowRight':
                nextImage();
                break;
            case 'ArrowUp':
                prevGroup();
                break;
            case 'ArrowDown':
                nextGroup();
                break;
        }
    }
});
"""

def main():
    parser = argparse.ArgumentParser(description="Immich Duplicate Manager")
    parser.add_argument("--server", help="Immich server URL (overrides auth.yml)")
    parser.add_argument("--api-key", help="Immich API key (overrides auth.yml)")
    parser.add_argument("--output-dir", default="duplicate_review", help="Output directory for review interface")
    parser.add_argument("--log-file", default="duplicate_manager.log", help="Log file for detailed output")
    parser.add_argument("--max-thumbnails", type=int, default=500, help="Maximum number of thumbnails to download (default: 500)")
    parser.add_argument("--skip-thumbnails", action="store_true", help="Skip thumbnail downloads (faster, but no visual review)")
    parser.add_argument("--live-thumbnails", action="store_true", help="Load thumbnails directly from Immich server (no downloads, works for large collections)")
    
    args = parser.parse_args()
    
    # Setup logging
    setup_logging(args.log_file)
    
    print("🔍 IMMICH DUPLICATE MANAGER")
    print("===========================")
    
    # Get server URL and API key
    if args.server and args.api_key:
        server_url = args.server
        api_key = args.api_key
        print(f"🔗 Using provided server: {server_url}")
    else:
        print(f"📖 Loading auth from: {AUTH_FILE}")
        server_url, api_key = load_auth()
        print(f"🔗 Using server: {server_url}")
    
    print(f"📝 Detailed logs: {args.log_file}")
    
    # Initialize manager
    manager = ImmichDuplicateManager(server_url, api_key)
    
    # Test connection
    if not manager.test_connection():
        sys.exit(1)
    
    # Get duplicates from Immich
    duplicates_data = manager.get_duplicates()
    if not duplicates_data:
        print("✅ No duplicates found in Immich")
        return
    
    # Analyze duplicates
    analyzed_groups = manager.analyze_duplicates(duplicates_data)
    if not analyzed_groups:
        print("✅ No actionable duplicate groups found")
        return
    
    # Create review interface
    if args.skip_thumbnails:
        print("⚡ Skipping thumbnail downloads for faster processing")
        output_path = manager.create_review_interface(analyzed_groups, args.output_dir, max_thumbnails=0)
    elif args.live_thumbnails:
        print("🌐 Using live thumbnails from Immich server (no downloads)")
        output_path = manager.create_review_interface(analyzed_groups, args.output_dir, max_thumbnails=0, live_thumbnails=True)
    else:
        output_path = manager.create_review_interface(analyzed_groups, args.output_dir, max_thumbnails=args.max_thumbnails)
    
    print()
    print("🚀 NEXT STEPS:")
    print(f"1. Open {output_path}/duplicate_review.html in your browser")
    print("2. Review each duplicate group visually")
    print("3. Select which files to keep/delete")
    print("4. Export your decisions as JSON")
    print("5. Use the decisions file to generate deletion scripts")
    print(f"📝 Check {args.log_file} for detailed processing logs")

if __name__ == "__main__":
    main()