# Bugs / TODO
- Check filepaths are relative, some have prefix of "Immich-Upload-Aid/" before argv
- `count_all_asset.py` shows live MOV/HEIC but sometimes these are other formats, so they can be mismatched.
- Create GUI for Immich-Upload-Aid, maybe html for now to not be platform specific. I'm on mac, this script ought to eventually run somewhere inline within a dedicated upload vm, thus linux. Win compat is also important for manual users, thus html for now maybe.


# Immich Upload Tools

Comprehensive toolkit for analyzing, uploading, and managing photo/video assets in Immich with advanced Live Photo detection and intelligent retry logic.

## 🎯 Key Features

- **Content Identifier-based Live Photo Detection** - Uses Apple's official metadata to accurately pair Live Photos
- **Smart Retry Logic** - Automatically retries failed uploads with failure handling
- **Checksum-based Duplicate Detection** - Prevents duplicate uploads using file content analysis
- **Progress Tracking** - Real-time upload progress with success/error statistics
- **Comprehensive Analysis** - Detailed reports on missing files, Live Photo pairs, and upload status
- **Advanced Duplicate Management** - Visual review interface with difference highlighting (see `duplicates/` folder)

## 🔍 Duplicate Management

Advanced duplicate detection and review tools in the `duplicates/` subfolder. Leverages Immich's built-in detection with enhanced visual interface for confident decision-making.

### Quick Start
```bash
# Large collections - live thumbnails from server (RECOMMENDED)
python duplicates/immich_duplicate_manager.py --live-thumbnails

# Small collections - download thumbnails locally
python duplicates/immich_duplicate_manager.py --max-thumbnails 100

# Data analysis only - no images
python duplicates/immich_duplicate_manager.py --skip-thumbnails

# Process decisions and create deletion scripts  
python duplicates/process_duplicate_decisions.py decisions.json duplicates_data.json --execute
```

### Key Features
- **Smart interface** - Side-by-side layout with difference highlighting
- **Full-screen modal** - Click images to zoom with Keep/Delete buttons
- **Intelligent filtering** - Ignores checksums and meaningless orientation differences
- **Recent duplicate detection** - Highlights photos uploaded years after capture
- **Safe workflow** - Visual review before any deletions

See `duplicates/README.md` for complete documentation.

## 🧠 Key Assumptions & Behaviors

### **Date & Timezone Handling**
- **Unix Epoch Dates (1969-1970)**: When file modification dates are corrupted to Unix epoch, they are replaced with EXIF creation dates from metadata
- **Missing Timezone in EXIF**: When EXIF creation dates lack timezone information, we assume they match the timezone of the file modification date
- **Default Timezone**: Files without any timezone information default to `US/Pacific` (configurable)
- **Video Date Priority**: For videos, we prioritize `ModifyDate` > `MediaCreateDate` > `TrackModifyDate` when primary creation dates are corrupted
- **Date Validation**: Dates outside the range 1990-2030 are considered corrupted and rejected in favor of fallback dates

### **Live Photo Detection Logic**
- **Content Identifier Priority**: Apple's Content Identifier metadata is the primary method for pairing Live Photos (98%+ accuracy)
- **Timestamp Fallback**: When Content Identifier is missing, files are paired by creation timestamp within 10 seconds
- **Cross-naming Assumption**: Live Photos can have completely different filenames (e.g., `ANLS0876.MP4 ↔ KLKS1763.HEIC`) but same Content Identifier
- **MOV Upload Logic**: If a HEIC file exists in Immich, its paired MOV is assumed to be uploaded (Immich may change MOV checksums during processing)
- **Missing Component Handling**: If only the MOV or HEIC component is missing, the file is marked for retry to complete the Live Photo pair

### **File Matching & Duplicate Detection**
- **Checksum-based Matching**: Files are considered identical if they have the same SHA1 checksum, regardless of filename
- **Filename Changes**: Files renamed in Immich are still detected as existing through checksum comparison
- **Multiple Files Same Name**: When multiple files have the same name in Immich, all are checked for checksum matches
- **Pagination Limitations**: If asset fetching misses files due to API pagination, fallback checksum search is performed

### **Upload & Retry Behavior**
- **Default Action**: All scripts perform their main action by default (fix/upload/process files)
- **Dry Run Mode**: Use `--dry-run` flag to preview changes without applying them
- **Retry Attempts**: Failed uploads are retried up to 3 times before being marked as permanently failed
- **Server Protection**: Connection limits and batch processing prevent overwhelming the Immich server
- **Resume Logic**: Interrupted uploads can be resumed by running the same command again

### **File Type & Format Assumptions**
- **AAE Files**: Apple metadata files are automatically excluded (Immich doesn't use them)
- **System Files**: `.DS_Store`, `.tmp`, `.dat` files are automatically skipped
- **RAW + JPEG Pairs**: Treated as separate files (not automatically paired like Live Photos)
- **Video Processing**: Immich may modify video file checksums during processing, so MOV files use special handling
- **File Extensions**: Case-insensitive matching (`.HEIC` = `.heic`)

### **Error Handling & Recovery**
- **Network Resilience**: Connection errors trigger exponential backoff and retry logic
- **Corrupted Metadata**: Files with invalid EXIF data fall back to filesystem timestamps
- **Missing Files**: Files that no longer exist locally are removed from retry lists
- **Permission Issues**: Files without read permissions are logged and skipped
- **API Limitations**: Large collections are processed in batches to avoid API timeouts

### **Directory Structure Assumptions**
- **Year Folders**: Directories named with 4-digit years (2015-2025) are automatically detected as year folders
- **Unix Epoch Folders**: Folders named `1969` or `1970` are checked first for corrupted timestamp files
- **Relative Paths**: All file paths are treated as relative to the specified base directory
- **Symlinks**: Symbolic links are followed and treated as regular files

### **Immich Integration Assumptions**
- **API Compatibility**: Scripts assume Immich v2.1.0+ API endpoints and response formats
- **Asset Metadata**: Immich preserves original filenames and provides checksum information
- **Live Photo Handling**: Immich automatically pairs Live Photos when both components are uploaded
- **Duplicate Detection**: Immich's "duplicate" response indicates the file already exists and is handled as success
- **Server Stability**: Connection limits are set conservatively to prevent server overload

These assumptions are based on extensive testing with real photo collections and Immich server behavior. They can be adjusted through configuration options where applicable.

## 📋 Complete Workflow Commands

### 1. Initial Analysis & Setup
```bash
# Count all assets and analyze Live Photos
python count_all_assets.py ./Images

# Fix photo timezones (run first if needed)
./fix_photo_timezones.sh ./Images

# Fix video timezones (run first if needed)  
./fix_video_timezones.sh ./Images
```

### 2. Upload Missing Files
```bash
# <directory> [--by-folder] [--skip-existing] [--max-connections _] [--batch-size _] [--test _] [--verbose] [--dry-run]

# Folder-by-folder upload (recommended for large collections)
python upload_to_immich.py ./Images --by-folder --skip-existing --max-connections 3
# OR
# Server-friendly upload with batch processing
python upload_to_immich.py ./Images --batch-size 100 --max-connections 5 --skip-existing
# OR
# Direct directory upload with duplicate detection
python upload_to_immich.py ./Images/2021 --skip-existing --verbose

```

### 3. Process Retry Lists (Automatic)
```bash
# The check_missing.py script check for missing assets in Immich vs local then retry uploading them.
# It will attempt uploads up to 3 times, then move persistent failures to fail lists
python check_missing.py ./Images

# Analyze specific year folder
python check_missing.py ./Images/2021 [--create-retry-folder] [--verbose] [--dry-run]

# This handles:
# - retry_upload_*.txt files (active retry lists)
# - Creates retry_upload_fail_*.txt for persistent failures
# - Removes completed retry lists automatically
```

### 4. Validate Accuracy
```bash
# Compares dates between local files and Immich assets to identify datetime mismatches.
python validateDates.py ./Images
```

## 🔧 Tool Details

### `check_missing.py` - Advanced Missing Asset Analysis
**Primary tool for finding and managing missing assets**

- **Content Identifier Detection**: Uses Apple's official Live Photo metadata for 98%+ accuracy
- **Smart Retry Logic**: Automatically processes retry lists with 3-attempt limit
- **Checksum Analysis**: Compares file content (not just names) with Immich assets
- **Cross-named Pair Detection**: Finds Live Photos even when files are renamed
- **Failure Management**: Moves persistently failing files to separate fail lists

### `upload_to_immich.py` - Advanced API Upload
**Robust file upload with comprehensive error handling and server-friendly features**

- **Folder-by-Folder Processing**: Process subfolders alphabetically (2015, 2016, 2017...)
- **Configurable Connection Limits**: Prevent server overload with --max-connections
- **Batch Processing**: Upload in batches with pauses using --batch-size
- **Resume Capability**: Automatically resume interrupted uploads via checkpoint files
- **Skip Existing**: Uses checksum matching to avoid duplicate uploads
- **Live Photo Detection**: Skips MOV files that are paired with existing HEIC files
- **Progress Tracking**: Real-time upload statistics with file size display
- **Network Resilience**: Dynamic timeouts with 3-retry logic and exponential backoff
- **Server Protection**: Configurable connection limits and rate limiting to prevent overload

### `count_all_assets.py` - Asset Analysis
**Comprehensive analysis of your photo/video collection**

- **Content Identifier Analysis**: Accurate Live Photo counting using Apple metadata
- **Upload Planning**: Calculates exact files that will be uploaded to Immich
- **Year-by-year Breakdown**: Detailed statistics by folder/year
- **File Type Analysis**: Complete breakdown of all file types and extensions

## 🚀 Recommended Workflow

### Complete Upload Process (New Collection)
```bash
# 1. Analyze your collection
python count_all_assets.py ./Images

# 2. Fix timezones if needed
./fix_photo_timezones.sh ./Images
./fix_video_timezones.sh ./Images

# 3. Upload everything (folder-by-folder for large collections)
python upload_to_immich.py ./Images --by-folder --skip-existing --max-connections 3

# 4. Check and retry any missing files
python check_missing.py ./Images
```

## 🎯 Advanced Features

### ✅ Server-Friendly Upload Options
- **Folder-by-Folder Mode**: `--by-folder` processes subfolders alphabetically (2015, 2016, 2017...)
- **Connection Limiting**: `--max-connections N` prevents overwhelming Immich server (default: 5)
- **Batch Processing**: `--batch-size N` uploads in batches with automatic pauses
- **Resume Capability**: Automatic resume of interrupted uploads via checkpoint files
- **Rate Limiting**: Automatic pauses between uploads and after connection errors

### ✅ Content Identifier Live Photo Detection
- **98%+ Accuracy**: Uses Apple's official Content Identifier metadata
- **Cross-named Detection**: Finds Live Photo pairs even when files are renamed (e.g., `ANLS0876.MP4 ↔ KLKS1763.HEIC`)
- **Fallback Support**: Falls back to timestamp matching for files without Content Identifier
- **Prevents Double Upload**: Automatically excludes Live Photo MOV files when HEIC is already uploaded

### ✅ Smart Retry Logic
- **Automatic Processing**: Detects and processes existing retry lists on startup
- **3-Attempt Limit**: Tries each file up to 3 times before marking as failed
- **Progress Tracking**: Only retries if files are actually being uploaded
- **Failure Management**: Moves persistent failures to `retry_upload_fail_*.txt` files
- **Clean State**: Removes completed retry lists automatically

### ✅ Checksum-based Analysis
- **Content Comparison**: Compares actual file content, not just filenames
- **Duplicate Prevention**: Skips files that already exist in Immich (by checksum)
- **Rename Detection**: Finds files even if they've been renamed in Immich
- **Integrity Verification**: Ensures uploaded files match local files exactly

### ✅ Comprehensive Reporting
- **Live Photo Statistics**: Shows pairs found by Content ID vs timestamp
- **Cross-named Pairs**: Lists Live Photos with different filenames
- **Missing File Breakdown**: Detailed analysis by file type and extension
- **Upload Progress**: Real-time success/error/duplicate counters
- **Log Files**: Detailed logs for troubleshooting and verification

## 📁 Supported File Types

### Images
- **Standard**: JPG, JPEG, PNG, GIF, BMP, TIFF, TIF, WebP
- **Modern**: HEIC, HEIF, AVIF  
- **RAW**: DNG, CR2, NEF, ARW, RAF, ORF, RW2, PEF, SRW, X3F

### Videos
- **Common**: MP4, MOV, AVI, MKV, WebM, M4V
- **Legacy**: 3GP, MPG, MPEG, WMV, FLV, ASF
- **Professional**: M2TS, MTS, TS

### Special Handling
- **Live Photos**: HEIC + MOV pairs detected by Content Identifier
- **AAE Files**: Skipped (Apple metadata files not needed by Immich)
- **System Files**: .DS_Store, .tmp, .dat files automatically excluded

## ⚙️ Configuration

### Authentication Setup
```bash
# Create auth config directory
mkdir -p ~/.config/immich

# Create auth file
cat > ~/.config/immich/auth.yml << EOF
url: "http://your-immich-server:2283"
key: "your-api-key-here"
EOF
```

### Dependencies
```bash
# Install Python dependencies
pip install -r requirements.txt

# Install exiftool (required for Live Photo detection)
brew install exiftool  # macOS
# or
sudo apt-get install libimage-exiftool-perl  # Ubuntu/Debian
```




## 🔍 Understanding the Output

### Live Photo Detection Results
```
✅ Found 396 Live Photo pairs (390 by Content ID, 6 by timestamp)
```
- **Content ID**: Pairs matched by Apple's official metadata (most accurate)
- **Timestamp**: Fallback matching for files without Content Identifier
- **Cross-named Pairs**: Shows Live Photos with different filenames

### Missing Asset Analysis
```
📊 RESULTS:
  Total files: 1929
  Definitely missing (not in Immich): 5
  Success rate: 99.7%
```
- **Total files**: All files found in the directory
- **Definitely missing**: Files not found in Immich by checksum
- **Success rate**: Percentage of files already in Immich

### Retry List Processing
```
Processing retry lists: 100%|████████| 1/1 [00:20<00:00]
  ✅ retry_upload_2021: 3 uploaded, 2 remaining
  📝 retry_upload_2021: Updated (2 files remaining)
```
- Shows progress through multiple retry attempts
- Updates retry lists with remaining files
- Moves persistent failures to fail lists after 3 attempts

## 🛠️ Troubleshooting

### Live Photo Detection Issues
```bash
# Check if exiftool is installed
exiftool -ver

# Manually check Content Identifier
exiftool -ContentIdentifier ./Images/2021/ANLS0876.MP4
exiftool -ContentIdentifier ./Images/2021/KLKS1763.HEIC
```

### Connection Issues
```bash
# Test Immich connection
curl -H "x-api-key: YOUR_KEY" http://your-server:2283/api/server-info

# Check auth config
cat ~/.config/immich/auth.yml
```

### Upload Failures
- **Check logs**: `upload_results.log` and `upload_errors.log`
- **High error rates**: Use `--max-connections 3` and `--batch-size 50` to reduce server load
- **Connection errors**: Reduce concurrent connections with `--max-connections 1`
- **Large files**: May timeout - check Immich server logs
- **Interrupted uploads**: Just run the same command again (automatic resume)
- **Network issues**: Use `--verbose` for detailed per-file output
- **Permissions**: Ensure files are readable

## 📊 Expected Results

### Typical Live Photo Detection Improvement
- **Before Content ID**: ~50 Live Photo pairs detected
- **After Content ID**: ~400+ Live Photo pairs detected  
- **Accuracy**: 98%+ pairs matched by official Apple metadata

### Upload Success Rates
- **Folder-by-folder uploads**: 95%+ success rate expected with proper connection limits
- **Server-friendly settings**: `--max-connections 3 --batch-size 100` typically achieves 98%+ success
- **New collections**: 99%+ success rate expected with appropriate settings
- **Missing asset recovery**: Depends on file integrity and network
- **Retry logic**: Up to 3 attempts per file before marking as failed
- **Resume capability**: Interrupted uploads can be resumed without starting over

### File Processing
- **AAE files**: Automatically excluded (metadata only)
- **Live Photo MOVs**: Excluded (in Immich response) when HEIC already exists
- **Duplicates**: Automatically detected and skipped
- **Cross-named files**: Properly detected and handled

The tools are designed to be **safe to run multiple times** - they'll skip files that are already uploaded correctly and only process what's actually missing. Any unskipped duplicate files should be caught by Immich too.
