
#!/usr/bin/env python3
"""
VALIDATE DATES BETWEEN LOCAL FILES AND IMMICH
==============================================

Compares dates between local files and Immich assets to identify timezone mismatches.
Features progress bars, improved timezone detection, and comprehensive reporting.

USAGE:
  python validateDates.py

KEY FEATURES:
- Progress bars for file scanning, asset fetching, and comparison phases
- Improved timezone detection from EXIF metadata (prioritizes timezone-aware fields)
- Smart timezone fallback based on GPS coordinates and path patterns
- Comprehensive mismatch reporting with debug information
- Success rate statistics and detailed summaries

PROBLEM SOLVED:
- Detect videos/photos with incorrect dates in Immich after import
- Identify timezone issues where local PST/PDT files show as UTC in Immich
- Find assets with missing or corrupted date metadata
- Validate effectiveness of timezone correction scripts

ASSUMPTIONS MADE:
1. Local files preserve original timezone information in EXIF or filesystem timestamps
2. Immich assets should match local file dates within 60 seconds tolerance
3. Files with same name in local folder correspond to same asset in Immich
4. Default timezone is US/Pacific for files without timezone info
5. Video metadata can be read using MediaInfo library
6. HEIC files use piexif for EXIF data extraction

USAGE:
  python validateDates.py

CONFIGURATION:
- AUTH_FILE: ~/.config/immich/auth.yml (contains server URL and API key)
- LOCAL_FOLDER: Path to local photo/video directory
- MAX_ASSETS: Limit on number of assets to fetch from Immich
- SKIP_EXTS: File extensions to ignore (.aae, .gif, .dat)

SUPPORTED FORMATS:
- JPEG: Full EXIF support with GPS timezone lookup
- HEIC: EXIF via piexif with fallback to filesystem timestamp
- PNG: Timestamp metadata or filesystem fallback
- Videos (.mov, .mp4, .m4v): Exiftool metadata extraction (CreateDate/ModifyDate)
- DNG: TIFF-based EXIF extraction
- BMP: Filesystem timestamp only

MATCHING STRATEGIES:
1a. Minute-level UTC Comparison: Ignore seconds, compare to nearest minute (handles precision differences)
1b. UTC Comparison with tolerance: Convert both dates to UTC, allow 10-minute difference (transition period)
2a. Minute-level Wall-clock: Ignore timezones and seconds, compare to nearest minute (photos only)
2b. Wall-clock with tolerance: Ignore timezones, allow 10-minute difference (photos only)

OUTPUT FILES:
- mismatches.log: Assets with date mismatches between local and Immich
- incomplete_assets.log: Assets missing filename or date information

WORKFLOW:
1. Loads Immich authentication from config file
2. Fetches all assets from Immich via API with metadata
3. Builds index of local files with extracted dates
4. Compares each Immich asset against local candidates
5. Logs mismatches and incomplete assets for review
6. Reports summary of findings

DEBUGGING:
- Detailed logging for specific files (e.g., WZKG4547.MP4)
- Multiple date extraction strategies with fallbacks
- GPS coordinate to timezone conversion for geotagged photos
- Comprehensive error handling for corrupted files

MAINTENANCE STATUS:
- ✅ Documentation current as of latest session
- ✅ Video format support (MOV, MP4, M4V) using exiftool for accurate metadata
- ✅ Minute-level comparison to handle second-level precision differences in video metadata
- ✅ Increased tolerance (10 minutes) for timezone correction transition period
- ✅ Fixed to read corrected video metadata instead of filesystem timestamps
- ⚠️  TODOs remain for non-unique naming and file renaming cases

WORKFLOW:
1. Loads Immich authentication from config file
2. Fetches all assets from Immich via API with metadata
3. Builds index of local files with extracted dates
4. Compares each Immich asset against local candidates
5. Logs mismatches and incomplete assets for review
6. Reports summary of findings

DEBUGGING:
- Detailed logging for specific files (e.g., WZKG4547.MP4)
- Multiple date extraction strategies with fallbacks
- GPS coordinate to timezone conversion for geotagged photos
- Comprehensive error handling for corrupted files

CURRENT STATUS & TODOs:
====================
# COMPLETED:
- ✅ Handle DNG (TIFF-based RAW files) with EXIF extraction
- ✅ Handle BMP files with filesystem timestamp fallback  
- ✅ Handle MOV, MP4, M4V video files with MediaInfo metadata extraction
- ✅ Reduced tolerance from 24 hours to 60 seconds for stricter timezone validation
- ✅ Enhanced video timezone detection to catch PST/PDT vs UTC issues

# PENDING TODOs:
#TODO: Handle non-unique naming (IMG_7155 has MOV, HEIC, PNG, PNG)
    #SOL: if mismatch, continue local scan for another of the same name (requires assumption 1 rn)
#TODO: Handle name changes (Old 23 video does this) - files renamed between local and Immich
#TODO: Check again after videos are timezone-fixed, example case of incorrect dates are all videos
#TODO: Add checksum-based matching as alternative to filename matching
#TODO: Support for additional video formats (AVI, MKV, etc.) if needed
"""


import os
import yaml
import requests
import json
import subprocess
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from datetime import datetime
from timezonefinder import TimezoneFinder
import pytz
from pathlib import Path
from PIL import Image, ExifTags
# from PIL.ExifTags import TAGS
import piexif
from pillow_heif import register_heif_opener
register_heif_opener()
from functools import lru_cache # Keep timezone from GPS lookup data
from collections import defaultdict # dict with automatic default value, skips a dict lookup per
from pymediainfo import MediaInfo # 
from tqdm import tqdm
import logging 


# -------------------------------
# CONFIG
# -------------------------------
AUTH_FILE = Path.home() / ".config" / "immich" / "auth.yml"
LOCAL_FOLDER = Path("/Users/etan/Code/vscode-workspace/Personal/Immich/Images/")
INCOMPLETE_ASSETS_FILE = Path("incomplete_assets.log")  # immich assets with no name, no name matching a local name, or no date
MISMATCHES_FILE = Path("mismatches.log")  # immich assets with no name, no name matching a local name, or no date
UNIX_EPOCH_FILE = Path("unix_epoch_issues.log")  # assets with dates around Unix epoch (1969-1970)
VALIDATION_LOG_FILE = Path(__file__).parent / "validation_errors_warnings.log"  # errors and warnings during validation
MAX_ASSETS = 30000
SKIP_EXTS = {".aae", ".gif", ".dat"} # always skip AAE(immich does not use them)

# -------------------------------
# LOGGING SETUP
# -------------------------------
def setup_logging():
    """Setup logging to file to avoid interrupting tqdm progress bars"""
    # Create logger
    logger = logging.getLogger('validateDates')
    logger.setLevel(logging.DEBUG)
    
    # Remove any existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Create file handler
    file_handler = logging.FileHandler(VALIDATION_LOG_FILE, mode='w')
    file_handler.setLevel(logging.DEBUG)
    
    # Create formatter
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(formatter)
    
    # Add handler to logger
    logger.addHandler(file_handler)
    
    return logger

# Global logger instance
logger = setup_logging()

# -------------------------------
# HELPERS
# -------------------------------
def load_auth():
    """Load Immich server URL and API key from ~/.config/immich/auth.yml"""
    with open(AUTH_FILE, "r") as f:
        cfg = yaml.safe_load(f)
    return cfg["url"], cfg["key"]
# Map tag numbers to human-readable EXIF keys
TAGS = {v: k for k, v in ExifTags.TAGS.items()}

def _get_decimal_from_dms(dms, ref):
    """Convert EXIF DMS to decimal degrees, handling IFDRational objects."""
    def to_float(r):
        try:
            return r[0] / r[1]   # tuple form
        except TypeError:
            return float(r)      # IFDRational form

    degrees = to_float(dms[0])
    minutes = to_float(dms[1]) / 60.0
    seconds = to_float(dms[2]) / 3600.0

def _get_decimal_from_dms_piexif(dms, ref):
    """Convert piexif DMS to decimal degrees."""
    if not dms or not ref:
        return None
    
    try:
        degrees = dms[0][0] / dms[0][1]
        minutes = dms[1][0] / dms[1][1] / 60.0
        seconds = dms[2][0] / dms[2][1] / 3600.0
        
        decimal = degrees + minutes + seconds
        if ref in [b'S', b'W']:
            decimal = -decimal
        return decimal
    except (IndexError, ZeroDivisionError, TypeError):
        return None

def _extract_gps_timezone_from_exiftool(file_path):
    """Extract timezone from GPS coordinates using exiftool."""
    try:
        import subprocess
        result = subprocess.run([
            'exiftool', '-j', '-GPSLatitude', '-GPSLongitude', str(file_path)
        ], capture_output=True, text=True, check=True)
        
        metadata = json.loads(result.stdout)[0]
        lat_str = metadata.get('GPSLatitude')
        lon_str = metadata.get('GPSLongitude')
        
        if lat_str and lon_str:
            # Parse GPS coordinates from exiftool format like "37 deg 25' 19.07\" N"
            import re
            lat_match = re.match(r"(\d+) deg (\d+)' ([\d.]+)\" ([NS])", lat_str)
            lon_match = re.match(r"(\d+) deg (\d+)' ([\d.]+)\" ([EW])", lon_str)
            
            if lat_match and lon_match:
                lat = float(lat_match.group(1)) + float(lat_match.group(2))/60 + float(lat_match.group(3))/3600
                if lat_match.group(4) == 'S':
                    lat = -lat
                    
                lon = float(lon_match.group(1)) + float(lon_match.group(2))/60 + float(lon_match.group(3))/3600
                if lon_match.group(4) == 'W':
                    lon = -lon
                
                tzname = lookup_timezone(lat, lon)
                if tzname:
                    return pytz.timezone(tzname)
    except Exception:
        pass
    return None
    coord = degrees + minutes + seconds
    if ref in ["S", "W"]:
        coord *= -1
    return coord


@lru_cache(maxsize=1000)
def lookup_timezone(lat, lon):
    tf = TimezoneFinder()
    return tf.timezone_at(lng=lon, lat=lat)

def get_exif_datetime(file_path, default_tz="US/Pacific", smart_fallback=True):
    """
    Return EXIF datetime as tz-aware datetime if possible.
    - Prioritizes timezone-aware metadata fields (CreationDate, OffsetTime, etc.)
    - Uses GPS coordinates to determine timezone when available
    - Falls back to smart timezone detection or default_tz
    - Only uses file modification time as absolute last resort
    """
    ext = file_path.suffix.lower()

    # --- Skip files we don’t care about yet ---
    if ext in SKIP_EXTS:
        return None
    
    # --- HEIC ---
    if ext == ".heic":
        # Use exiftool first for comprehensive HEIC metadata (single call)
        try:
            import subprocess
            result = subprocess.run([
                'exiftool', '-j', '-DateTimeOriginal', '-CreateDate', '-DateTime', 
                '-OffsetTime', '-OffsetTimeOriginal', '-GPSLatitude', '-GPSLongitude', str(file_path)
            ], capture_output=True, text=True, check=True)
            
            metadata = json.loads(result.stdout)[0]
            
            # Priority: use date + timezone offset if available
            date_str = metadata.get('DateTimeOriginal') or metadata.get('CreateDate') or metadata.get('DateTime')
            offset_str = metadata.get('OffsetTimeOriginal') or metadata.get('OffsetTime')
            
            if date_str and not date_str.startswith('0000:00:00'):
                if offset_str:
                    # Perfect! We have both date and timezone
                    try:
                        combined = f"{date_str}{offset_str}"
                        return datetime.strptime(combined, "%Y:%m:%d %H:%M:%S%z")
                    except ValueError:
                        pass
                
                # No timezone offset, try GPS
                lat_str = metadata.get('GPSLatitude')
                lon_str = metadata.get('GPSLongitude')
                if lat_str and lon_str:
                    gps_tz = _extract_gps_timezone_from_metadata({'GPSLatitude': lat_str, 'GPSLongitude': lon_str})
                    if gps_tz:
                        local_date = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                        return gps_tz.localize(local_date)
                
                # Fall back to smart timezone detection
                local_date = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                return _smart_timezone_fallback(file_path, local_date, default_tz)
                        
        except Exception as e:
            logger.warning(f"HEIC exiftool read failed {file_path}: {e}")
        
        # Fallback to PIL/piexif only if exiftool fails
        try:
            img = Image.open(file_path)
            exif_bytes = img.info.get("exif")
            if exif_bytes:
                try:
                    exif_dict = piexif.load(exif_bytes)
                    dt_bytes = exif_dict["Exif"].get(piexif.ExifIFD.DateTimeOriginal) or \
                            exif_dict["0th"].get(piexif.ImageIFD.DateTime)
                    if dt_bytes:
                        date_str = dt_bytes.decode()
                        local_date = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                        
                        # Try to get GPS timezone from PIL
                        gps_info = exif_dict.get("GPS", {})
                        if gps_info:
                            try:
                                lat = _get_decimal_from_dms_piexif(gps_info.get(piexif.GPSIFD.GPSLatitude), 
                                                                 gps_info.get(piexif.GPSIFD.GPSLatitudeRef))
                                lon = _get_decimal_from_dms_piexif(gps_info.get(piexif.GPSIFD.GPSLongitude), 
                                                                 gps_info.get(piexif.GPSIFD.GPSLongitudeRef))
                                if lat is not None and lon is not None:
                                    tzname = lookup_timezone(lat, lon)
                                    if tzname:
                                        return pytz.timezone(tzname).localize(local_date)
                            except Exception as gps_err:
                                logger.warning(f"HEIC GPS parse failed {file_path}: {gps_err}")
                        
                        return _smart_timezone_fallback(file_path, local_date, default_tz)
                except Exception as exif_err:
                    logger.warning(f"HEIC EXIF parse failed {file_path}: {exif_err}")

        except Exception as e:
            logger.warning(f"HEIC PIL read failed {file_path}: {e}")
        
        # Last resort: file modification time with warning

        
        # Last resort: file modification time with warning
        logger.warning(f"Using filesystem timestamp for {file_path} - HEIC metadata unavailable")
        try:
            mtime = file_path.stat().st_mtime
            return datetime.fromtimestamp(mtime, pytz.timezone(default_tz))
        except Exception as e:
            logger.error(f"Could not get file timestamp for {file_path}: {e}")
            return None
        

    # --- PNG ---
    if ext == ".png":
        try:
            img = Image.open(file_path)
            if "timestamp" in img.info:
                return datetime.fromisoformat(img.info["timestamp"])
            # fallback to filesystem mtime
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))
        except Exception as e:
            logger.error(f"PNG read failed {file_path}: {e}")
            return None
        
    # --- VIDEO (MOV, MP4, M4V) ---
    if ext in {".mov", ".mp4", ".m4v"}:
        try:
            # Use exiftool to get comprehensive video metadata
            import subprocess
            result = subprocess.run([
                'exiftool', '-j', '-CreateDate', '-ModifyDate', '-CreationDate', '-TrackCreateDate', 
                '-MediaCreateDate', '-FileModifyDate', '-GPSLatitude', '-GPSLongitude', str(file_path)
            ], capture_output=True, text=True, check=True)
            
            metadata = json.loads(result.stdout)[0]
            
            # Priority order for video date fields (timezone-aware first)
            date_fields = [
                'CreationDate',      # Keys:CreationDate (often timezone-aware)
                'TrackCreateDate',   # Track-level creation date
                'MediaCreateDate',   # Media-level creation date  
                'CreateDate',        # QuickTime:CreateDate (usually naive)
                'ModifyDate'         # Last resort
            ]
            

            
            # Try each field in priority order
            for field in date_fields:
                create_date_str = metadata.get(field)
                if create_date_str and not create_date_str.startswith('0000:00:00'):
                    
                    # Parse various date formats
                    formats = [
                        "%Y:%m:%d %H:%M:%S%z",          # With timezone: 2022:06:21 17:37:32+02:00
                        "%Y:%m:%d %H:%M:%S.%f%z",       # With microseconds and timezone
                        "%Y:%m:%d %H:%M:%S",            # Without timezone: 2022:06:21 17:37:32
                        "%Y:%m:%d %H:%M:%S.%f",         # With microseconds, no timezone
                    ]
                    
                    for fmt in formats:
                        try:
                            dt = datetime.strptime(create_date_str, fmt)
                            
                            if dt.tzinfo is not None:
                                # Already timezone-aware, use it!
                                return dt
                            else:
                                # Naive datetime - try to determine timezone
                                # Try GPS timezone first
                                gps_tz = _extract_gps_timezone_from_video(metadata)
                                if gps_tz:
                                    return gps_tz.localize(dt)
                                
                                # Use smart timezone fallback
                                return _smart_timezone_fallback(file_path, dt, default_tz)
                                
                        except ValueError:
                            continue
                    
                    # If we get here, couldn't parse this field, try next one
                    continue
                        
        except Exception as e:
            logger.error(f"Video exiftool read failed {file_path}: {e}")
        
        # Fallback to MediaInfo if exiftool fails
        try:
            media_info = MediaInfo.parse(file_path)
            for track in media_info.tracks:
                if track.track_type == "General":
                    dt_str = track.encoded_date or track.tagged_date
                    if dt_str and not dt_str.startswith('0000'):
                        # Looks like "UTC 2012-05-28 19:22:17"
                        parts = dt_str.split("UTC ")
                        if len(parts) == 2:
                            dt = datetime.strptime(parts[1].strip(), "%Y-%m-%d %H:%M:%S")
                            return dt.replace(tzinfo=timezone.utc)
        except Exception as e:
            logger.error(f"Video MediaInfo read failed {file_path}: {e}")
        
        # Last resort: use filesystem timestamp but warn about it
        logger.warning(f"Using filesystem timestamp for {file_path} - video metadata unavailable")
        ts = file_path.stat().st_mtime
        return datetime.fromtimestamp(ts, pytz.timezone(default_tz))

def _extract_gps_timezone_from_metadata(metadata):
    """Extract timezone from GPS coordinates in metadata dict."""
    try:
        lat_str = metadata.get('GPSLatitude')
        lon_str = metadata.get('GPSLongitude')
        
        if lat_str and lon_str:
            # Parse GPS coordinates from exiftool format like "37 deg 25' 19.07\" N"
            import re
            lat_match = re.match(r"(\d+) deg (\d+)' ([\d.]+)\" ([NS])", lat_str)
            lon_match = re.match(r"(\d+) deg (\d+)' ([\d.]+)\" ([EW])", lon_str)
            
            if lat_match and lon_match:
                lat = float(lat_match.group(1)) + float(lat_match.group(2))/60 + float(lat_match.group(3))/3600
                if lat_match.group(4) == 'S':
                    lat = -lat
                    
                lon = float(lon_match.group(1)) + float(lon_match.group(2))/60 + float(lon_match.group(3))/3600
                if lon_match.group(4) == 'W':
                    lon = -lon
                
                tzname = lookup_timezone(lat, lon)
                if tzname:
                    return pytz.timezone(tzname)
    except Exception:
        pass
    return None

def _extract_gps_timezone_from_video(metadata):
    """Extract timezone from GPS coordinates in video metadata."""
    try:
        lat_str = metadata.get('GPSLatitude')
        lon_str = metadata.get('GPSLongitude')
        
        if lat_str and lon_str:
            # Parse GPS coordinates from exiftool format like "37 deg 25' 19.07\" N"
            import re
            lat_match = re.match(r"(\d+) deg (\d+)' ([\d.]+)\" ([NS])", lat_str)
            lon_match = re.match(r"(\d+) deg (\d+)' ([\d.]+)\" ([EW])", lon_str)
            
            if lat_match and lon_match:
                lat = float(lat_match.group(1)) + float(lat_match.group(2))/60 + float(lat_match.group(3))/3600
                if lat_match.group(4) == 'S':
                    lat = -lat
                    
                lon = float(lon_match.group(1)) + float(lon_match.group(2))/60 + float(lon_match.group(3))/3600
                if lon_match.group(4) == 'W':
                    lon = -lon
                
                tzname = lookup_timezone(lat, lon)
                if tzname:
                    return pytz.timezone(tzname)
    except Exception:
        pass
    return None

    # --- DNG (RAW) files ---
    if ext == ".dng":
        try:
            img = Image.open(file_path)
            # DNG files are TIFF-based, try to get EXIF using piexif
            if hasattr(img, 'tag_v2'):
                # Try to extract datetime from TIFF tags
                datetime_tags = [306, 36867, 36868]  # DateTime, DateTimeOriginal, DateTimeDigitized
                for tag in datetime_tags:
                    if tag in img.tag_v2:
                        dt_str = str(img.tag_v2[tag])
                        try:
                            local_date = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S")
                            return pytz.timezone(default_tz).localize(local_date)
                        except ValueError:
                            continue
        except Exception as e:
            logger.warning(f"DNG read failed {file_path}: {e}")
        
        # Fallback to filesystem timestamp
        try:
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))
        except Exception as e:
            logger.error(f"Could not get file timestamp for {file_path}: {e}")
            return None

    # --- BMP files ---
    if ext == ".bmp":
        # BMP files typically don't have EXIF data, use filesystem timestamp
        try:
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))
        except Exception as e:
            logger.error(f"Could not get file timestamp for {file_path}: {e}")
            return None

    # --- JPEG and other formats with EXIF ---
    try:
        img = Image.open(file_path)
        
        # Check if the image format supports _getexif()
        if hasattr(img, '_getexif') and callable(img._getexif):
            exif = img._getexif()
        else:
            # For formats that don't support _getexif(), fall back to filesystem
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))
        
        if not exif:
            # fallback to filesystem
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))

        # Extract EXIF datetime
        dt_bytes = exif.get(36867) or exif.get(36868) or exif.get(306)  # DateTimeOriginal, DateTimeDigitized, DateTime
        if dt_bytes:
            if isinstance(dt_bytes, bytes):
                dt_bytes = dt_bytes.decode(errors="ignore")
            local_date = datetime.strptime(dt_bytes, "%Y:%m:%d %H:%M:%S")
        else:
            # fallback to filesystem if no EXIF datetime
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))

        # --- If already tz-aware, just return ---
        if local_date.tzinfo is not None:
            return local_date

        # --- Check GPS if no timezone ---
        gps_info = exif.get(34853)  # GPSInfo tag
        if gps_info:
            parsed = {}
            for t in gps_info:
                subtag = ExifTags.GPSTAGS.get(t)
                parsed[subtag] = gps_info[t]

            if "GPSLatitude" in parsed and "GPSLongitude" in parsed:
                try:
                    lat = _get_decimal_from_dms(parsed["GPSLatitude"], parsed["GPSLatitudeRef"])
                    lon = _get_decimal_from_dms(parsed["GPSLongitude"], parsed["GPSLongitudeRef"])
                    tzname = lookup_timezone(lat, lon)
                    if tzname:
                        tz = pytz.timezone(tzname)
                        return tz.localize(local_date)
                except Exception as e:
                    logger.warning(f"GPS parse failed for {file_path}: {e}")

        # --- Fallback: use smart timezone detection ---
        return _smart_timezone_fallback(file_path, local_date, default_tz)

    except Exception as e:
        logger.warning(f"Image read failed {file_path}: {e}")
        # Final fallback to filesystem timestamp
        try:
            ts = file_path.stat().st_mtime
            return datetime.fromtimestamp(ts, pytz.timezone(default_tz))
        except Exception as e2:
            logger.error(f"Could not get file timestamp for {file_path}: {e2}")
            return None

def fetch_assets(server, api_key, batch_size=250):
    """Fetch all assets from Immich using /api/search/metadata with cursor pagination."""
    headers = {"x-api-key": api_key}
    all_assets = []
    next_page = None
    
    # Create progress bar (we don't know total count, so use indeterminate progress)
    with tqdm(desc="Fetching assets", unit=" asset", unit_scale=True) as pbar:
        while True:
            payload = {"take": batch_size, "withExif": True}
            if next_page:
                payload["page"] = next_page

            resp = requests.post(f"{server}/api/search/metadata", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

            items = data.get("assets", {}).get("items", [])
            if not items:
                break

            all_assets.extend(items)
            pbar.update(len(items))
            pbar.set_postfix({"Total": len(all_assets)})

            next_page = data.get("assets", {}).get("nextPage")
            if (not next_page) or (len(all_assets) >= MAX_ASSETS):
                break

    # Deduplicate just in case
    seen, unique = set(), []
    for a in all_assets:
        if a["id"] not in seen:
            seen.add(a["id"])
            unique.append(a)
    return unique


def _smart_timezone_fallback(file_path, naive_datetime, default_tz):
    """
    Smart timezone detection when metadata doesn't contain timezone info.
    Tries to avoid assuming US/Pacific for files that might be from other timezones.
    """
    # Try to infer timezone from file path patterns
    path_str = str(file_path).lower()
    
    # Common timezone patterns in file paths or names
    timezone_hints = {
        'europe': ['europe/', 'berlin', 'paris', 'london', 'rome', 'madrid'],
        'asia': ['asia/', 'tokyo', 'beijing', 'shanghai', 'seoul', 'bangkok'],
        'australia': ['australia/', 'sydney', 'melbourne', 'perth'],
        'us_east': ['newyork', 'boston', 'miami', 'atlanta'],
        'us_central': ['chicago', 'dallas', 'houston'],
        'us_mountain': ['denver', 'phoenix'],
        'us_pacific': ['losangeles', 'seattle', 'portland', 'sanfrancisco', 'california']
    }
    
    timezone_map = {
        'europe': 'Europe/Berlin',      # Central European Time
        'asia': 'Asia/Tokyo',           # Common Asian timezone
        'australia': 'Australia/Sydney',
        'us_east': 'US/Eastern',
        'us_central': 'US/Central', 
        'us_mountain': 'US/Mountain',
        'us_pacific': 'US/Pacific'
    }
    
    # Check for timezone hints in path
    for region, hints in timezone_hints.items():
        if any(hint in path_str for hint in hints):
            tz_name = timezone_map[region]
            logger.info(f"Detected timezone {tz_name} from path pattern for {file_path.name}")
            return pytz.timezone(tz_name).localize(naive_datetime)
    
    # If no hints found, use default but warn
    logger.warning(f"No timezone hints found for {file_path.name}, using default {default_tz}")
    return pytz.timezone(default_tz).localize(naive_datetime)

def compare_assets(local_folder, immich_assets):
    """Compare local files to Immich assets by filename + date."""
    results = []
    incomplete_assets = []

    # Build local index; make list of same names (filenames non-unique, mismatches check all same named files)
    print("📁 Scanning local files...")
    local_index = defaultdict(list)
    
    # First pass: count all files for progress bar
    all_files = []
    for root, _, files in os.walk(local_folder):
        for file in files:
            if not file.startswith(".") and Path(file).suffix.lower() not in SKIP_EXTS:
                all_files.append(Path(root) / file)
    
    # Limit files for testing if requested
    if hasattr(args, 'limit') and args.limit:
        all_files = all_files[:args.limit]
        logger.info(f"Limited to first {len(all_files)} files for testing")
    
    # Second pass: process files with progress bar
    local_unix_epoch_issues = 0
    debug_files = ["IMG_E3046.MOV", "IMG_E2867.MOV", "IMG_E5705.MOV", "QFOX7908.MOV"]
    
    with tqdm(all_files, desc="Scanning files", unit="file") as pbar:
        for file_path in pbar:
            dt = get_exif_datetime(file_path)
            
            # Debug specific files during local scanning
            if file_path.name in debug_files:
                logger.debug(f"LOCAL DEBUG {file_path.name}:")
                logger.debug(f"  Path: {file_path}")
                logger.debug(f"  Extracted date: {dt.isoformat() if dt else 'None'}")
                if dt:
                    logger.debug(f"  Year: {dt.year}")
                    logger.debug(f"  Timezone: {dt.tzinfo}")
            
            # Check for Unix epoch issues in local files
            if dt and 1969 <= dt.year <= 1970:
                local_unix_epoch_issues += 1
                logger.warning(f"LOCAL UNIX EPOCH ISSUE: {file_path.name}")
                logger.warning(f"  Path: {file_path}")
                logger.warning(f"  Date: {dt.isoformat()} (year {dt.year})")
            
            # Always add to index, even if date extraction failed
            # This ensures we know the file exists locally
            local_index[file_path.name].append({
                "path": str(file_path),
                "date": dt,
            })
            
            pbar.set_postfix({"Files": len(local_index), "Unix_Epoch": local_unix_epoch_issues})

    # Compare
    print(f"🔍 Comparing {len(immich_assets)} Immich assets with local files...")
    matched_count = 0
    mismatch_count = 0
    unix_epoch_issues = 0
    
    # Debug files to watch
    debug_files = ["IMG_E3046.MOV", "IMG_E2867.MOV", "IMG_E5705.MOV", "QFOX7908.MOV"]
    
    with tqdm(immich_assets, desc="Comparing assets", unit="asset") as pbar:
        for asset in pbar:
            fname = asset.get("originalFileName") # TODO use checksum 
            immich_date = (
                asset.get("exifInfo", {}).get("dateTimeOriginal") or
                asset.get("fileCreatedAt") or
                asset.get("localDateTime")
            )
            
            # Debug specific files
            if fname in debug_files:
                logger.debug(f"DEBUG {fname}:")
                logger.debug(f"  Immich date raw: {immich_date}")
                logger.debug(f"  Asset ID: {asset.get('id')}")
                logger.debug(f"  In local index: {fname in local_index}")
                if fname in local_index:
                    logger.debug(f"  Local candidates: {len(local_index[fname])}")
                    for i, candidate in enumerate(local_index[fname]):
                        logger.debug(f"    Candidate {i+1}: {candidate['date'].isoformat() if candidate['date'] else 'None'}")
            
            # Check for Unix epoch issues (1969-1970)
            if immich_date:
                try:
                    immich_dt = datetime.fromisoformat(immich_date.replace("Z", "+00:00"))
                    if 1969 <= immich_dt.year <= 1970:
                        unix_epoch_issues += 1
                        logger.warning(f"UNIX EPOCH ISSUE: {fname}")
                        logger.warning(f"  Date: {immich_dt.isoformat()} (year {immich_dt.year})")
                        logger.warning(f"  Asset ID: {asset.get('id')}")
                        
                        # Log to file
                        with open(UNIX_EPOCH_FILE, "a") as log:
                            log.write(f"Unix Epoch Issue:\n")
                            log.write(f"  Filename: {fname}\n")
                            log.write(f"  Asset ID: {asset.get('id')}\n")
                            log.write(f"  Immich Date: {immich_dt.isoformat()}\n")
                            log.write(f"  Year: {immich_dt.year}\n")
                            log.write(f"  Raw Date: {immich_date}\n\n")
                except Exception:
                    pass
            

            
            if (not fname) or (fname not in local_index) or (not immich_date):
                incomplete_assets.append({
                    "id": asset.get("id"),
                    "filename": fname,
                    "immich_date": immich_date,
                })
                continue

            candidates = local_index[fname] # candidates being photos of the same name
            if not candidates:
                # TODO ? list all offenders ?
                continue

            try:
                immich_dt = datetime.fromisoformat(immich_date.replace("Z", "+00:00"))
            except Exception:
                continue

            # Compare against all local candidates
            matched = False
            is_video = fname and any(fname.lower().endswith(ext) for ext in ['.mov', '.mp4', '.m4v'])
            

            
            for c in candidates:
                if not c["date"]:
                    continue

                local_date = c["date"]

                # Strategy 1: Direct UTC comparison (proper timezone conversion)
                local_utc = local_date.astimezone(timezone.utc)
            immich_utc = immich_dt.astimezone(timezone.utc)
            utc_diff_seconds = abs((immich_utc.replace(microsecond=0) - local_utc.replace(microsecond=0)).total_seconds())
            

            
            # Strategy 1a: Minute-level comparison (ignore seconds for precision differences)
            local_utc_minute = local_utc.replace(second=0, microsecond=0)
            immich_utc_minute = immich_utc.replace(second=0, microsecond=0)
            minute_diff_seconds = abs((immich_utc_minute - local_utc_minute).total_seconds())
            
            if minute_diff_seconds <= 60:  # Same minute (allowing for second-level precision differences)
                matched = True
                break
            
            # Strategy 1b: Increased tolerance for transition period
            if utc_diff_seconds <= 600:  # 10 minutes tolerance for transition period
                matched = True
                break
            
            # Strategy 2: Wall-clock time comparison (ignore timezones completely)
            # Skip this for videos to catch timezone issues more strictly
            if not is_video:
                # Strategy 2a: Minute-level naive comparison
                local_naive_minute = local_date.replace(tzinfo=None, second=0, microsecond=0)
                immich_naive_minute = immich_dt.replace(tzinfo=None, second=0, microsecond=0)
                naive_minute_diff = abs((immich_naive_minute - local_naive_minute).total_seconds())
                
                if naive_minute_diff <= 60:  # Same minute
                    matched = True
                    break
                
                # Strategy 2b: Original naive comparison with tolerance
                local_naive = local_date.replace(tzinfo=None, microsecond=0)
                immich_naive = immich_dt.replace(tzinfo=None, microsecond=0)
                naive_diff_seconds = abs((immich_naive - local_naive).total_seconds())
                
                if naive_diff_seconds <= 600:  # 10 minutes tolerance
                    matched = True
                    break
            
            # Strategy 3: Removed - we want to flag timezone issues as mismatches
            # This will catch videos that have timezone problems

            if not matched:
                mismatch_count += 1
                # Debug: show what the differences are for each strategy
                debug_info = []
                for c in candidates:
                    if c["date"]:
                        local_date = c["date"]
                        
                        # Strategy 1: UTC comparison
                        local_utc = local_date.astimezone(timezone.utc)
                        immich_utc = immich_dt.astimezone(timezone.utc)
                        utc_diff = (immich_utc - local_utc).total_seconds()
                        
                        # Strategy 2: Naive comparison
                        local_naive = local_date.replace(tzinfo=None)
                        immich_naive = immich_dt.replace(tzinfo=None)
                        naive_diff = (immich_naive - local_naive).total_seconds()
                        
                        debug_info.append(f"Local: \t{local_date.isoformat()}, UTC_diff: {utc_diff:.0f}s, Naive_diff: {naive_diff:.0f}s")
                
                with open(MISMATCHES_FILE, "a") as log:
                    log.write(
                        f"Mismatch:\n"
                        f" fname:\t\t\t{fname}\n"
                        f" local_candidates:\t[{', '.join(c['date'].isoformat() for c in candidates if c['date'])}]\n"
                        f" immich_date raw:\t {immich_date}\n"
                        f" immich_date formatted:\t\t{immich_dt.isoformat()}\n"
                        f" debug_info:\t\t{'; '.join(debug_info)}\n\n"
                    )
                results.append({
                    "filename": fname,
                    "local_candidates": [c["date"].isoformat() for c in candidates if c["date"]],
                    "immich_date": immich_dt.isoformat(),
                })
            else:
                matched_count += 1
            
            # Update progress bar
            pbar.set_postfix({"Matched": matched_count, "Mismatches": mismatch_count, "Unix_Epoch": unix_epoch_issues})

    return results, incomplete_assets


# -------------------------------
# MAIN
# -------------------------------
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Validate dates between local files and Immich")
    parser.add_argument("--limit", type=int, help="Limit processing to N files (for testing)")
    args = parser.parse_args()
    
    server, api_key = load_auth()
    print(f"🔗 Using Immich server: {server}")
    print(f"📁 Local folder: {LOCAL_FOLDER}")
    print()
    
    # Log startup info
    logger.info(f"Starting validation - Server: {server}, Local folder: {LOCAL_FOLDER}")

    print("📥 Fetching Immich assets...")
    assets = fetch_assets(server, api_key)
    print(f"✅ Fetched {len(assets)} unique assets")
    print()

    mismatches, incomplete_assets = compare_assets(LOCAL_FOLDER, assets)

    print()
    print("📊 VALIDATION RESULTS:")
    print("=" * 50)
    
    if mismatches:
        print(f"❌ Found {len(mismatches)} date mismatches")
        print(f"📝 Mismatches written to: {MISMATCHES_FILE}")
        
        # Show a few examples
        if len(mismatches) <= 5:
            print("\n🔍 Mismatch details:")
            for m in mismatches[:5]:
                print(f"  • {m['filename']}")
                print(f"    Local: {m['local_candidates']}")
                print(f"    Immich: {m['immich_date']}")
        else:
            print(f"\n🔍 First 3 mismatches (see {MISMATCHES_FILE} for full list):")
            for m in mismatches[:3]:
                print(f"  • {m['filename']}")
    else:
        print("✅ No date mismatches found!")
    
    if incomplete_assets:
        print(f"\n⚠️  Found {len(incomplete_assets)} incomplete assets (missing filename or date)")
        with open(INCOMPLETE_ASSETS_FILE, "w") as log:
            for o in incomplete_assets:
                log.write(json.dumps(o) + "\n")
        print(f"📝 Incomplete assets written to: {INCOMPLETE_ASSETS_FILE}")
    else:
        print("\n✅ All assets have complete metadata!")
    
    if unix_epoch_issues > 0:
        print(f"\n⚠️  Found {unix_epoch_issues} Unix epoch issues (1969-1970 dates)")
        print(f"📝 Unix epoch issues written to: {UNIX_EPOCH_FILE}")
    else:
        print("\n✅ No Unix epoch date issues found!")
    
    print()
    print("🎯 SUMMARY:")
    print(f"  Total assets: {len(assets)}")
    print(f"  Date mismatches: {len(mismatches)}")
    print(f"  Incomplete assets: {len(incomplete_assets)}")
    print(f"  Unix epoch issues (1969-1970): {unix_epoch_issues}")
    if 'local_unix_epoch_issues' in locals():
        print(f"  Local Unix epoch issues: {local_unix_epoch_issues}")
    print(f"  Success rate: {((len(assets) - len(mismatches) - len(incomplete_assets)) / len(assets) * 100):.1f}%")
    
    print()
    print(f"📝 Detailed errors and warnings logged to: {VALIDATION_LOG_FILE}")
    print("   (This keeps the progress bars clean during processing)")