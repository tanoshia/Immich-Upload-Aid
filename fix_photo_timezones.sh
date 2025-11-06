#!/bin/bash
#
# PHOTO TIMEZONE FIXING PIPELINE
# ===============================
#
# USAGE:
#   ./fix_photo_timezones.sh <directory>                    # Safe mode: copy photos needing fixes to {year}p folders
#   ./fix_photo_timezones.sh <directory> --replace          # Replace mode: fix photos directly in original folders
#   ./fix_photo_timezones.sh <directory> --direct           # Safe mode: single year folder
#   ./fix_photo_timezones.sh <directory> --direct --replace # Replace mode: single year folder
#
# EXAMPLES:
#   ./fix_photo_timezones.sh ./Images                       # Safe: copy and fix photos needing fixes (no merge yet)
#   ./fix_photo_timezones.sh ./Images --replace             # Fast: fix photos directly in place
#   ./fix_photo_timezones.sh ./Images/2021 --direct         # Safe: single year folder
#   ./fix_photo_timezones.sh ./Images/2021 --direct --replace # Fast: single year folder
#
# PROCESSING MODES:
# 1. Safe Mode (default): Copy photos needing fixes to {year}p folders, fix copies, preserve originals
# 2. Replace Mode (--replace): Fix photos directly in original folders (faster, no copying)
# 3. Direct Mode (--direct): Process single year folder specified in path
# 4. Base Mode (default): Process all year subfolders (2015, 2016, etc.)
#
# WHAT IT FIXES:
# - Unix epoch file modification dates (1969-1970) - sets to EXIF creation date
# - Photos missing DateTimeOriginal EXIF data (common from social media)
# - Uses file modification time with proper timezone information
# - Sets DateTimeOriginal and OffsetTimeOriginal fields for Immich compatibility
# - Creates detailed logs of all changes made
#
# SUPPORTED FILE TYPES:
# - Processed: .jpg, .jpeg, .png, .heic, .heif, .tiff, .tif, .webp
# - Excluded: .bmp (no EXIF support), .aae (metadata only), Live Photo .mov files (just video part)
#
# SPECIAL FILE HANDLING:
# - BMP files: Skipped entirely (no EXIF metadata support)
# - AAE files: Ignored (Apple metadata files)
# - Live Photos: MOV companions excluded (HEIC file represents the Live Photo)
# - Social media photos: Primary target (often missing DateTimeOriginal, generally stripped in the name of privary)
#
# SPACE REQUIREMENTS:
# - Safe mode: Requires up to 2x space for photos needing fixes (temporary {year}p folders)
# - Replace mode: No extra space needed (modifies originals directly)
# - Backup files: Temporary .backup files during processing (cleaned up automatically)
# - Log files: Minimal space for photo_timezone_fixes.log
#
# ASSUMPTIONS:
# - File modification time represents original photo timestamp with correct timezone
# - Photos missing DateTimeOriginal are from social media or similar sources
# - exiftool is installed and available in PATH
# - Sufficient disk space for safe mode operations
# - Year folders follow YYYY naming convention (2015, 2016, etc.)
#
# PIPELINE STEPS:
# 0. Checks for Unix epoch date issues (1969/1970 folders first, then regular folders)
# 1. Scans for photos missing DateTimeOriginal metadata
# 2. Applies timezone corrections using file modification timestamps
# 3. Logs all changes to photo_timezone_fixes.log
#
# SAFETY:
# - Preview mode shows what would be changed without making modifications
# - Creates backups before making changes and restores on failure
# - Only modifies photos that actually need fixing
# - Preserves original file modification timestamps
#

# Parse command line arguments
if [ $# -eq 0 ]; then
    echo "❌ Error: Please specify a directory"
    echo "Usage: $0 <directory> [--replace] [--direct] [--dry-run]"
    echo "Examples:"
    echo "  $0 ./Images"
    echo "  $0 ./Images --replace"
    echo "  $0 ./Images/2021 --direct"
    echo "  $0 ./Images/2021 --direct --replace"
    echo "  $0 ./Images/2021 --direct --dry-run"
    exit 1
fi

BASE_DIR="$1"
REPLACE_MODE=false
DIRECT_MODE=false
DRY_RUN_MODE=false

# Parse remaining arguments
shift
while [[ $# -gt 0 ]]; do
    case $1 in
        --replace)
            REPLACE_MODE=true
            shift
            ;;
        --direct)
            DIRECT_MODE=true
            shift
            ;;
        --dry-run)
            DRY_RUN_MODE=true
            shift
            ;;
        *)
            echo "❌ Unknown option: $1"
            exit 1
            ;;
    esac
done

# Validate arguments
if [ "$REPLACE_MODE" = true ] && [ "$DRY_RUN_MODE" = true ]; then
    echo "❌ Error: --replace cannot be used with --dry-run"
    exit 1
fi

# Display mode
if [ "$DRY_RUN_MODE" = true ]; then
    echo "� PHOTO TIMEZONE FIXING PIPELINE (DRY RUN MODE)"
    echo "================================================"
    echo "📋 DRY RUN: Preview changes without modifying files"
elif [ "$REPLACE_MODE" = true ]; then
    echo "📸 PHOTO TIMEZONE FIXING PIPELINE (REPLACE MODE)"
    echo "================================================="
    echo "⚠️  WARNING: This will modify original photo files!"
else
    echo "📸 PHOTO TIMEZONE FIXING PIPELINE (SAFE MODE)"
    echo "=============================================="
    echo "📋 SAFE MODE: Will copy photos needing fixes to {year}p folders"
fi

if [ "$DIRECT_MODE" = true ]; then
    echo "📁 Processing single folder: $BASE_DIR"
else
    echo "📁 Processing directory: $BASE_DIR"
fi

echo "Started at: $(date)"
echo ""

# Configuration for year detection
YEARS=(2015 2016 2017 2018 2019 2020 2021 2022 2023 2024 2025)

# Check if base directory exists
if [ ! -d "$BASE_DIR" ]; then
    echo "❌ Error: Base directory $BASE_DIR not found"
    exit 1
fi



# Clear previous log
if [ -f "photo_timezone_fixes.log" ]; then
    rm photo_timezone_fixes.log
fi

# STEP 0: Check for Unix epoch date issues first
echo "🕐 STEP 0: CHECKING FOR UNIX EPOCH DATE ISSUES"
echo "=============================================="

unix_epoch_fixed=0
unix_epoch_failed=0

# Check for dedicated 1969/1970 folders first
for epoch_year in 1969 1970; do
    epoch_folder="${BASE_DIR}/${epoch_year}"
    if [ -d "$epoch_folder" ]; then
        echo "⚠️  Found Unix epoch folder: $epoch_folder"
        echo "🔧 Fixing Unix epoch dates in $epoch_folder..."
        
        python Immich-Upload-Aid/fix_unix_epoch_simple.py "$epoch_folder"
        result=$?
        
        if [ $result -eq 0 ]; then
            echo "✅ Unix epoch fixes completed for $epoch_folder"
            ((unix_epoch_fixed++))
        else
            echo "❌ Unix epoch fixes failed for $epoch_folder"
            ((unix_epoch_failed++))
        fi
        echo ""
    fi
done

# Check for Unix epoch files in regular year folders
if [ "$DIRECT_MODE" = true ]; then
    # Check single folder for Unix epoch files
    echo "🔍 Checking $BASE_DIR for Unix epoch files..."
    python Immich-Upload-Aid/fix_unix_epoch_simple.py "$BASE_DIR"
    if [ $? -eq 0 ]; then
        echo "✅ Unix epoch check completed for $BASE_DIR"
    fi
else
    # Check all year folders for Unix epoch files
    for year in "${YEARS[@]}"; do
        folder="${BASE_DIR}/${year}"
        if [ -d "$folder" ]; then
            echo "🔍 Checking $folder for Unix epoch files..."
            python Immich-Upload-Aid/fix_unix_epoch_simple.py "$folder"
            if [ $? -eq 0 ]; then
                echo "✅ Unix epoch check completed for $folder"
            fi
        fi
    done
fi

if [ $unix_epoch_fixed -gt 0 ] || [ $unix_epoch_failed -gt 0 ]; then
    echo ""
    echo "📊 UNIX EPOCH SUMMARY:"
    echo "✅ Fixed: $unix_epoch_fixed folders"
    echo "❌ Failed: $unix_epoch_failed folders"
    echo ""
fi

if [ "$REPLACE_MODE" = true ]; then
    echo "🔧 STEP 1: FIXING PHOTO TIMEZONES DIRECTLY IN ORIGINAL FOLDERS"
    echo "=============================================================="
else
    echo "🔍 STEP 1: COPYING PHOTOS NEEDING TIMEZONE FIXES TO {year}p FOLDERS"
    echo "=================================================================="
fi

success_count=0
failure_count=0

if [ "$DIRECT_MODE" = true ]; then
    # Process single year folder
    folder_name=$(basename "$BASE_DIR")
    echo "Processing single folder: $folder_name"
    
    if [ "$DRY_RUN_MODE" = true ]; then
        # Dry run mode: preview changes without modifying files
        python Immich-Upload-Aid/fix_photo_timezones.py "$BASE_DIR" --direct --dry-run --timezone US/Pacific
    elif [ "$REPLACE_MODE" = true ]; then
        # Fix photos directly in original folder
        python Immich-Upload-Aid/fix_photo_timezones.py "$BASE_DIR" --direct --replace --timezone US/Pacific
    else
        # Safe mode: copy photos needing fixes to {year}p folder and fix copies
        python Immich-Upload-Aid/fix_photo_timezones.py "$BASE_DIR" --direct --timezone US/Pacific
    fi
    result=$?
    
    if [ $result -eq 0 ]; then
        echo "✅ $folder_name completed successfully"
        ((success_count++))
    else
        echo "❌ $folder_name failed"
        ((failure_count++))
    fi
else
    # Process all year folders
    for year in "${YEARS[@]}"; do
        folder="${BASE_DIR}/${year}"
        if [ -d "$folder" ]; then
            echo ""
            echo "Processing $folder..."
            
            if [ "$DRY_RUN_MODE" = true ]; then
                # Dry run mode: preview changes without modifying files
                python Immich-Upload-Aid/fix_photo_timezones.py "$folder" --direct --dry-run --timezone US/Pacific
            elif [ "$REPLACE_MODE" = true ]; then
                # Fix photos directly in original folder
                python Immich-Upload-Aid/fix_photo_timezones.py "$folder" --direct --replace --timezone US/Pacific
            else
                # Safe mode: copy photos needing fixes to {year}p folder and fix copies
                python Immich-Upload-Aid/fix_photo_timezones.py "$folder" --direct --timezone US/Pacific
            fi
            result=$?
            
            if [ $result -eq 0 ]; then
                echo "✅ $folder completed successfully"
                ((success_count++))
            else
                echo "❌ $folder failed"
                ((failure_count++))
            fi
        else
            echo "⚠️  Folder $folder not found, skipping"
        fi
    done
fi

echo ""
echo "🎯 PHOTO FIXING SUMMARY:"
echo "========================"
if [ $unix_epoch_fixed -gt 0 ] || [ $unix_epoch_failed -gt 0 ]; then
    echo "🕐 Unix epoch fixes: $unix_epoch_fixed successful, $unix_epoch_failed failed"
fi
echo "📸 Timezone fixes: $success_count successful, $failure_count failed"

echo ""
echo "📝 DETAILED LOGS:"
echo "=================="
if [ -f "photo_timezone_fixes.log" ]; then
    photo_fixes=$(grep -c "Status: SUCCESS" photo_timezone_fixes.log 2>/dev/null || echo "0")
    photo_failures=$(grep -c "Status: FAILED" photo_timezone_fixes.log 2>/dev/null || echo "0")
    echo "📸 Photo fixes: $photo_fixes successful, $photo_failures failed"
    echo "📝 Detailed logs: photo_timezone_fixes.log"
    
    if [ $photo_fixes -gt 0 ]; then
        echo ""
        echo "💡 NEXT STEPS:"
        echo "1. Review photo_timezone_fixes.log for details of all changes"
        echo "2. Test upload a few fixed photos to Immich to verify correct timestamps"
        echo "3. Upload remaining photos with: python upload_to_immich.py <directory>"
    fi
else
    echo "📸 No photos needed timezone fixes"
fi

# Final state is now handled by the Python script

echo ""
echo "Completed at: $(date)"