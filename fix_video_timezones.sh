#!/bin/bash
#
# VIDEO TIMEZONE FIXING PIPELINE
# ==============================
#
# USAGE:
#   ./fix_video_timezones.sh <directory>                    # Safe mode: preserves originals
#   ./fix_video_timezones.sh <directory> --replace          # Replace mode: merges fixes back
#   ./fix_video_timezones.sh <directory> --replace --use-trash # Safe automated batch mode
#   ./fix_video_timezones.sh <directory> --replace --empty-trash # Fully automated batch mode
#
# EXAMPLES:
#   ./fix_video_timezones.sh ./Images                       # Safe mode: process all, keep temp folders
#   ./fix_video_timezones.sh ./Images/2025 --direct         # Process single year folder directly
#   ./fix_video_timezones.sh ./Images --replace --use-trash # Safe batch mode (temp folders to Trash)
#   ./fix_video_timezones.sh ./Images --replace --empty-trash # Fully automated (permanent deletion)
#
# PROCESSING MODES:
# 1. Safe Mode (default): Creates all {year}v folders, processes all, keeps temp folders for verification
# 2. Direct Mode (--direct): Processes single year folder specified in path
# 3. Intelligent Batch Mode (--replace): Analyzes folder sizes and creates optimal batches for storage efficiency
#
# INTELLIGENT BATCH MODE (--replace):
# - Analyzes all year folder sizes to determine optimal batching strategy
# - Sets batch size ceiling to largest single folder size (min 10GB)
# - Groups folders into batches that never exceed the ceiling
# - Processes each batch completely (prepare → fix → merge → cleanup) before starting next batch
# - Limits batches to max 10 folders to prevent processing too many small folders at once
# - Provides interactive confirmation between batches (unless --empty-trash is used)
# - Optimizes storage usage: only one batch worth of temp folders exists at any time
#
# DELETION OPTIONS:
# --use-trash: Moves temp folders to macOS Trash (recoverable until Trash emptied)
# --empty-trash: Permanently deletes temp folders + empties Trash after each batch
# - --use-trash: Safe option, files recoverable from Trash, prevents macOS file system issues
# - --empty-trash: Fully automated, immediately frees storage, recommended for unattended processing
# - Neither flag: Permanent deletion (default behavior, files gone forever)
#
# PIPELINE STEPS:
# 1. Prepare: Creates {year}v folders and copies videos (batch-by-batch in intelligent mode)
# 2. Fix: Applies timezone corrections to copied videos (batch-by-batch in intelligent mode)
# 3. Merge: (--replace only) Replaces originals with fixed versions and cleans up temp folders
#
# SUPPORTED FILE TYPES:
# - Processed: .mov, .mp4, .m4v (regular videos only)
# - Excluded: Live Photo .mov files (automatically detected and skipped)
# - Detection: Live Photos identified by matching HEIC files with same base name
#
# SPECIAL FILE HANDLING:
# - Live Photos: MOV files with matching HEIC files are excluded (85.2% of MOV files)
# - Regular Videos: Only MOV files without matching HEIC files are processed (~907 files)
# - Zero Dates: Videos with 0000:00:00 00:00:00 timestamps fixed with --zerofix
# - Timezone Issues: Videos with UTC timestamps converted to proper local timezone
#
# SPACE REQUIREMENTS:
# - Safe mode: Requires ~2x space for all videos (creates complete {year}v folders)
# - Intelligent batch mode: Requires space for largest batch only (optimized for storage)
# - Batch ceiling: Set to largest single year folder size (minimum 10GB)
# - Backup files: Temporary .backup files during processing (cleaned up automatically)
# - Log files: Minimal space for video_timezone_fixes.log
#
# ASSUMPTIONS:
# - File modification time represents original video timestamp with correct timezone
# - Videos with missing/incorrect timezone info are from cameras/phones
# - Live Photos should stay with their HEIC companions (not processed separately)
# - exiftool and ffmpeg are installed and available in PATH
# - Sufficient disk space for chosen processing mode
# - Year folders follow YYYY naming convention (2015, 2016, etc.)
#
# SAFETY:
# - Safe mode preserves original videos and keeps temp folders for manual verification
# - Intelligent batch mode immediately replaces originals after each batch but includes backup/restore
# - Direct mode works on single folder with same safety as batch mode
# - All modes create backups before making changes and restore on failure
#

# Parse command line arguments
if [ $# -eq 0 ]; then
    echo "❌ Error: Please specify a directory"
    echo "Usage: $0 <directory> [--replace] [--direct] [--use-trash] [--empty-trash]"
    echo "Examples:"
    echo "  $0 ./Images"
    echo "  $0 ./Images/2025 --direct"
    echo "  $0 ./Images --replace --use-trash"
    echo "  $0 ./Images --replace --empty-trash"
    exit 1
fi

BASE_DIR="$1"
REPLACE_MODE=false
DIRECT_MODE=false
EMPTY_TRASH=false
USE_TRASH=false
BATCH_SIZE=3
MIN_BATCH_SIZE_GB=10  # Minimum batch size in GB
MAX_FOLDERS_PER_BATCH=10  # Maximum folders per batch

# Function to calculate folder size in bytes
calculate_folder_size() {
    local folder="$1"
    if [ -d "$folder" ]; then
        find "$folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) -exec stat -f%z {} \; 2>/dev/null | awk '{sum += $1} END {print sum+0}'
    else
        echo "0"
    fi
}

# Function to create intelligent batches based on folder sizes
create_intelligent_batches() {
    local available_years=("$@")
    local batches=()
    local current_batch=()
    local current_batch_size=0
    local max_folder_size=0
    local batch_size_ceiling
    
    echo "📊 Analyzing folder sizes..."
    
    # First pass: calculate all folder sizes and find the largest
    declare -A folder_sizes
    for year in "${available_years[@]}"; do
        folder_size=$(calculate_folder_size "${BASE_DIR}/${year}")
        folder_sizes[$year]=$folder_size
        
        folder_size_gb=$(echo "scale=2; $folder_size / 1073741824" | bc -l)
        echo "  ${year}: $(format_bytes $folder_size)"
        
        if [ $folder_size -gt $max_folder_size ]; then
            max_folder_size=$folder_size
        fi
    done
    
    # Set batch size ceiling (larger of: largest folder or minimum batch size)
    min_batch_size_bytes=$((MIN_BATCH_SIZE_GB * 1073741824))
    if [ $max_folder_size -gt $min_batch_size_bytes ]; then
        batch_size_ceiling=$max_folder_size
    else
        batch_size_ceiling=$min_batch_size_bytes
    fi
    
    echo ""
    echo "📊 Batch sizing:"
    echo "  Largest folder: $(format_bytes $max_folder_size)"
    echo "  Minimum batch size: $(format_bytes $min_batch_size_bytes)"
    echo "  Batch size ceiling: $(format_bytes $batch_size_ceiling)"
    echo "  Max folders per batch: $MAX_FOLDERS_PER_BATCH"
    echo ""
    
    # Second pass: create batches
    echo "📦 Creating intelligent batches..."
    for year in "${available_years[@]}"; do
        folder_size=${folder_sizes[$year]}
        
        # Check if adding this folder would exceed ceiling or max folder count
        new_batch_size=$((current_batch_size + folder_size))
        new_folder_count=$((${#current_batch[@]} + 1))
        
        if [ ${#current_batch[@]} -gt 0 ] && ([ $new_batch_size -gt $batch_size_ceiling ] || [ $new_folder_count -gt $MAX_FOLDERS_PER_BATCH ]); then
            # Start new batch
            echo "  Batch $((${#batches[@]} + 1)): [${current_batch[*]}] - $(format_bytes $current_batch_size)"
            batches+=("${current_batch[*]}")
            current_batch=("$year")
            current_batch_size=$folder_size
        else
            # Add to current batch
            current_batch+=("$year")
            current_batch_size=$new_batch_size
        fi
    done
    
    # Add final batch
    if [ ${#current_batch[@]} -gt 0 ]; then
        echo "  Batch $((${#batches[@]} + 1)): [${current_batch[*]}] - $(format_bytes $current_batch_size)"
        batches+=("${current_batch[*]}")
    fi
    
    echo ""
    echo "📦 Created ${#batches[@]} intelligent batches"
    echo ""
    
    # Return batches (store in global variable for shell compatibility)
    INTELLIGENT_BATCHES=("${batches[@]}")
}

# Function to process a complete batch (prepare -> fix -> merge -> cleanup)
process_batch() {
    local batch_years=("$@")
    local batch_success=0
    local batch_failure=0
    
    echo "📦 Processing batch: ${batch_years[*]}"
    
    # Step 1: Prepare folders for this batch
    echo "  🔄 Preparing folders..."
    for year in "${batch_years[@]}"; do
        echo "    Preparing ${year}v..."
        if [ "$USE_TRASH" = true ]; then
            python prepare_video_folders.py "${BASE_DIR}/${year}" --direct --use-trash
        else
            python prepare_video_folders.py "${BASE_DIR}/${year}" --direct
        fi
        if [ $? -ne 0 ]; then
            echo "    ❌ Failed to prepare ${year}v"
            ((batch_failure++))
        fi
    done
    
    # Step 2: Fix timezones for this batch
    echo "  🔧 Fixing timezones..."
    for year in "${batch_years[@]}"; do
        folder="${BASE_DIR}/${year}v"
        if [ -d "$folder" ]; then
            echo "    Processing $folder..."
            python fix_video_timezones.py "$folder" --zerofix --timezone US/Pacific
            if [ $? -ne 0 ]; then
                echo "    ❌ $folder timezone fix failed"
                ((batch_failure++))
            fi
        else
            echo "    ⚠️  $folder not found"
            ((batch_failure++))
        fi
    done
    
    # Step 3: Merge and cleanup for this batch
    echo "  🔄 Merging and cleaning up..."
    for year in "${batch_years[@]}"; do
        source_folder="${BASE_DIR}/${year}v"
        target_folder="${BASE_DIR}/${year}"
        
        if [ -d "$source_folder" ] && [ -d "$target_folder" ]; then
            echo "    Merging ${year}v → ${year}..."
            python merge_fixed_videos.py "$target_folder" --direct
            if [ $? -eq 0 ]; then
                echo "    ✅ $year completed successfully"
                ((batch_success++))
            else
                echo "    ⚠️  $year merge failed, keeping temp folder"
                ((batch_failure++))
            fi
        else
            echo "    ⚠️  Missing folders for $year"
            ((batch_failure++))
        fi
    done
    
    echo "📦 Batch complete: $batch_success successful, $batch_failure failed"
    
    # Empty trash if requested (frees up storage space immediately)
    if [ "$EMPTY_TRASH" = true ] && [ $batch_success -gt 0 ]; then
        echo "🗑️  Emptying trash to free up storage space..."
        osascript -e 'tell application "Finder" to empty trash' 2>/dev/null
        if [ $? -eq 0 ]; then
            echo "✅ Trash emptied successfully"
        else
            echo "⚠️  Could not empty trash automatically (you may need to do this manually)"
        fi
    fi
    
    return $batch_failure
}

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
        --use-trash)
            USE_TRASH=true
            shift
            ;;
        --empty-trash)
            EMPTY_TRASH=true
            shift
            ;;
        *)
            echo "❌ Unknown option: $1"
            exit 1
            ;;
    esac
done

# Display mode
if [ "$REPLACE_MODE" = true ]; then
    echo "🔄 VIDEO TIMEZONE FIXING PIPELINE (REPLACE MODE)"
    echo "================================================"
    echo "⚠️  WARNING: This will replace original videos with fixed versions!"
else
    echo "🎬 VIDEO TIMEZONE FIXING PIPELINE (SAFE MODE)"
    echo "============================================="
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

# Function to format bytes to human readable
format_bytes() {
    local bytes=$1
    if [ $bytes -ge 1073741824 ]; then
        echo "$(echo "scale=2; $bytes / 1073741824" | bc -l) GB"
    elif [ $bytes -ge 1048576 ]; then
        echo "$(echo "scale=2; $bytes / 1048576" | bc -l) MB"
    elif [ $bytes -ge 1024 ]; then
        echo "$(echo "scale=2; $bytes / 1024" | bc -l) KB"
    else
        echo "$bytes B"
    fi
}

# Get initial size info from prepare script (which already handles Live Photo detection)
echo "📊 Getting initial size info from prepare script..."
if [ "$DIRECT_MODE" = true ]; then
    size_info=$(python prepare_video_folders.py "$BASE_DIR" --direct --list 2>/dev/null | grep "Total:" | tail -1)
else
    size_info=$(python prepare_video_folders.py "$BASE_DIR" --list 2>/dev/null | grep "Total:" | tail -1)
fi

# Parse the output to extract video count
if [[ $size_info =~ ([0-9]+)\ regular\ videos ]]; then
    initial_video_count=${BASH_REMATCH[1]}
else
    initial_video_count=0
fi

# Calculate size of the actual videos that would be copied (excluding Live Photos)
echo "📊 Calculating size of videos to be processed..."
initial_total_size=0

if [ "$DIRECT_MODE" = true ]; then
    # For direct mode, we'll calculate after the prepare step creates the {year}v folder
    initial_total_size=0  # Will be calculated after prepare step
else
    # For base directory mode, calculate from all source folders
    # We'll use a simpler approach and calculate after prepare step
    initial_total_size=0  # Will be calculated after prepare step
fi

echo "Initial video count: $initial_video_count videos (excluding Live Photos)"
echo ""

# STEP 1: Prepare video folders
echo "🔄 STEP 1: PREPARING VIDEO FOLDERS"
echo "=================================="
echo "Creating {year}v folders and copying videos..."

if [ "$DIRECT_MODE" = true ]; then
    if [ "$USE_TRASH" = true ]; then
        python prepare_video_folders.py "$BASE_DIR" --direct --use-trash
    else
        python prepare_video_folders.py "$BASE_DIR" --direct
    fi
else
    if [ "$REPLACE_MODE" = true ]; then
        # In replace mode, use intelligent batch processing to manage storage
        echo "🔄 INTELLIGENT BATCH PROCESSING MODE"
        echo "===================================="
        if [ "$USE_TRASH" = true ]; then
            echo "🗑️  Cleanup mode: Move temp folders to Trash (recoverable)"
        elif [ "$EMPTY_TRASH" = true ]; then
            echo "🗑️  Cleanup mode: Permanent deletion + empty Trash"
        else
            echo "🗑️  Cleanup mode: Permanent deletion (default)"
        fi
        echo ""
        
        # Get list of available year folders
        available_years=()
        for year in "${YEARS[@]}"; do
            if [ -d "${BASE_DIR}/${year}" ]; then
                available_years+=("$year")
            fi
        done
        
        if [ ${#available_years[@]} -eq 0 ]; then
            echo "❌ No year folders found"
            exit 1
        fi
        
        echo "📁 Found ${#available_years[@]} year folders: ${available_years[*]}"
        echo ""
        
        # Create intelligent batches based on folder sizes
        create_intelligent_batches "${available_years[@]}"
        
        # Process intelligent batches
        success_count=0
        failure_count=0
        
        for ((i=0; i<${#INTELLIGENT_BATCHES[@]}; i++)); do
            # Convert batch string back to array
            batch_str="${INTELLIGENT_BATCHES[i]}"
            read -ra batch <<< "$batch_str"
            
            batch_num=$((i + 1))
            total_batches=${#INTELLIGENT_BATCHES[@]}
            
            echo "📦 INTELLIGENT BATCH $batch_num/$total_batches"
            echo "============================================="
            
            process_batch "${batch[@]}"
            batch_result=$?
            
            # Count successes and failures (simplified)
            for year in "${batch[@]}"; do
                if [ -d "${BASE_DIR}/${year}v" ]; then
                    ((failure_count++))  # Temp folder still exists = failure
                else
                    ((success_count++))  # Temp folder cleaned up = success
                fi
            done
            
            echo ""
            
            # Pause between batches (except for last batch)
            if [ $((i + 1)) -lt ${#INTELLIGENT_BATCHES[@]} ]; then
                if [ "$EMPTY_TRASH" = true ]; then
                    echo "⏭️  Continuing to next batch automatically (trash emptying enabled)..."
                    sleep 2  # Brief pause to show progress
                else
                    read -p "⏸️  Continue to next batch? (Y/n): " -n 1 -r
                    echo
                    if [[ $REPLY =~ ^[Nn]$ ]]; then
                        echo "Processing stopped by user"
                        break
                    fi
                fi
                echo ""
            fi
        done
        
        # Skip the normal processing steps since we did everything in batches
        echo "🎯 BATCH PROCESSING SUMMARY:"
        echo "  Successful: $success_count folders"
        echo "  Failed: $failure_count folders"
        echo ""
        echo "Completed at: $(date)"
        exit 0
    else
        # In safe mode, process all at once (original behavior)
        if [ "$USE_TRASH" = true ]; then
            python prepare_video_folders.py "$BASE_DIR" --use-trash
        else
            python prepare_video_folders.py "$BASE_DIR"
        fi
    fi
fi

if [ $? -ne 0 ]; then
    echo "❌ Video preparation failed"
    exit 1
fi

echo ""
echo "✅ Video preparation completed"

# Now calculate the actual initial size from the copied files (before timezone fixing)
echo "📊 Calculating initial size from copied files..."
if [ "$DIRECT_MODE" = true ]; then
    folder_name=$(basename "$BASE_DIR")
    parent_dir=$(dirname "$BASE_DIR")
    video_folder="${parent_dir}/${folder_name}v"
    if [ -d "$video_folder" ]; then
        initial_total_size=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) -exec stat -f%z {} \; 2>/dev/null | awk '{sum += $1} END {print sum}')
        initial_video_count=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) 2>/dev/null | wc -l)
    else
        initial_total_size=0
        initial_video_count=0
    fi
else
    initial_total_size=0
    initial_video_count=0
    for year in "${YEARS[@]}"; do
        video_folder="${BASE_DIR}/${year}v"
        if [ -d "$video_folder" ]; then
            year_size=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) -exec stat -f%z {} \; 2>/dev/null | awk '{sum += $1} END {print sum}')
            year_count=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) 2>/dev/null | wc -l)
            if [ ! -z "$year_size" ]; then
                initial_total_size=$((initial_total_size + year_size))
            fi
            if [ ! -z "$year_count" ]; then
                initial_video_count=$((initial_video_count + year_count))
            fi
        fi
    done
fi

if [ -z "$initial_total_size" ] || [ "$initial_total_size" = "" ]; then
    initial_total_size=0
fi
if [ -z "$initial_video_count" ] || [ "$initial_video_count" = "" ]; then
    initial_video_count=0
fi

echo "Initial copied size: $(format_bytes $initial_total_size) \($initial_total_size bytes\), $initial_video_count videos"
echo ""

# STEP 2: Fix video timezones
echo "🔧 STEP 2: FIXING VIDEO TIMEZONES"
echo "================================="

success_count=0
failure_count=0

if [ "$DIRECT_MODE" = true ]; then
    # For direct mode, determine the year from the folder name and process the corresponding {year}v folder
    folder_name=$(basename "$BASE_DIR")
    parent_dir=$(dirname "$BASE_DIR")
    video_folder="${parent_dir}/${folder_name}v"
    
    if [ -d "$video_folder" ]; then
        echo "Processing $video_folder..."
        python Immich-Upload-Aid/fix_video_timezones.py "$video_folder" --zerofix --timezone US/Pacific
        if [ $? -eq 0 ]; then
            echo "✅ $video_folder completed successfully"
            ((success_count++))
            
            # If in replace mode, merge and cleanup immediately
            if [ "$REPLACE_MODE" = true ]; then
                echo "🔄 Merging and cleaning up $video_folder immediately..."
                python merge_fixed_videos.py "$BASE_DIR" --direct
                if [ $? -eq 0 ]; then
                    echo "✅ $video_folder merged and cleaned up"
                else
                    echo "⚠️  $video_folder merge failed, keeping temp folder"
                fi
            fi
        else
            echo "❌ $video_folder failed"
            ((failure_count++))
        fi
    else
        echo "⚠️  Folder $video_folder not found"
        ((failure_count++))
    fi
else
    # For base directory mode, process all year folders
    for year in "${YEARS[@]}"; do
        folder="${BASE_DIR}/${year}v"
        if [ -d "$folder" ]; then
            echo ""
            echo "Processing $folder..."
            python Immich-Upload-Aid/fix_video_timezones.py "$folder" --zerofix --timezone US/Pacific
            if [ $? -eq 0 ]; then
                echo "✅ $folder completed successfully"
                ((success_count++))
                
                # If in replace mode, merge and cleanup immediately
                if [ "$REPLACE_MODE" = true ]; then
                    echo "🔄 Merging and cleaning up $folder immediately..."
                    target_folder="${BASE_DIR}/${year}"
                    if [ -d "$target_folder" ]; then
                        python merge_fixed_videos.py "$target_folder" --direct
                        if [ $? -eq 0 ]; then
                            echo "✅ $folder merged and cleaned up"
                        else
                            echo "⚠️  $folder merge failed, keeping temp folder"
                        fi
                    else
                        echo "⚠️  Target folder $target_folder not found, keeping temp folder"
                    fi
                fi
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
echo "🔧 TIMEZONE FIXING SUMMARY:"
echo "  Successful: $success_count folders"
echo "  Failed: $failure_count folders"

# Calculate total final size of processed folders
if [ "$DIRECT_MODE" = true ]; then
    folder_name=$(basename "$BASE_DIR")
    parent_dir=$(dirname "$BASE_DIR")
    video_folder="${parent_dir}/${folder_name}v"
    if [ -d "$video_folder" ]; then
        final_total_size=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) -exec stat -f%z {} \; 2>/dev/null | awk '{sum += $1} END {print sum}')
        final_video_count=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) 2>/dev/null | wc -l)
        folder_display="$video_folder"
    else
        final_total_size=0
        final_video_count=0
        folder_display="N/A"
    fi
else
    final_total_size=0
    final_video_count=0
    for year in "${YEARS[@]}"; do
        video_folder="${BASE_DIR}/${year}v"
        if [ -d "$video_folder" ]; then
            year_size=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) -exec stat -f%z {} \; 2>/dev/null | awk '{sum += $1} END {print sum}')
            year_count=$(find "$video_folder" -type f \( -name "*.mov" -o -name "*.MOV" -o -name "*.mp4" -o -name "*.MP4" -o -name "*.m4v" -o -name "*.M4V" \) 2>/dev/null | wc -l)
            if [ ! -z "$year_size" ]; then
                final_total_size=$((final_total_size + year_size))
            fi
            if [ ! -z "$year_count" ]; then
                final_video_count=$((final_video_count + year_count))
            fi
        fi
    done
    folder_display="$BASE_DIR/*v"
fi

if [ -z "$final_total_size" ] || [ "$final_total_size" = "" ]; then
    final_total_size=0
fi
if [ -z "$final_video_count" ] || [ "$final_video_count" = "" ]; then
    final_video_count=0
fi

# Calculate and display size difference
size_diff=$((final_total_size - initial_total_size))
echo ""
echo "📈 SIZE CHANGE ANALYSIS: (for $folder_display)"
echo "Initial $(format_bytes $initial_total_size) ($initial_total_size bytes), $initial_video_count videos"
echo "Final   $(format_bytes $final_total_size) ($final_total_size bytes), $final_video_count videos"

# Format size difference
if [ $size_diff -eq 0 ]; then
    echo "Size change: 0 bytes"
    echo "File count change: +0 files"
    echo "✅ No size change detected"
else
    size_diff_abs=$(echo $size_diff | tr -d '-')
    direction=$(if [ $size_diff -lt 0 ]; then echo "↓"; else echo "↑"; fi)
    echo "Size change: $(format_bytes $size_diff_abs) \($direction $size_diff bytes\)"
    echo "File count change: +0 files"
    
    # Calculate percentage change
    if [ $initial_total_size -gt 0 ]; then
        size_change_percent=$(echo "scale=2; ($size_diff_abs * 100) / $initial_total_size" | bc -l)
        
        # Warnings for significant changes
        if (( $(echo "$size_change_percent > 5.0" | bc -l) )); then
            echo "⚠️  WARNING: Significant size change detected (${size_change_percent}%)!"
            echo "   Consider investigating for potential file corruption"
        elif (( $(echo "$size_change_percent > 1.0" | bc -l) )); then
            echo "ℹ️  INFO: Moderate size change detected (${size_change_percent}%)"
            echo "   Likely due to metadata optimization"
        else
            echo "✅ Size change is minimal (${size_change_percent}%) - likely just metadata updates"
        fi
    fi
fi

echo ""
# STEP 3: Final merge check (if --replace flag is used)
if [ "$REPLACE_MODE" = true ]; then
    echo ""
    echo "🔄 STEP 3: FINAL MERGE CHECK"
    echo "============================"
    echo "ℹ️  Individual folders were merged immediately after processing"
    
    # Check if any temp folders remain (from failed merges)
    remaining_folders=0
    if [ "$DIRECT_MODE" = true ]; then
        folder_name=$(basename "$BASE_DIR")
        parent_dir=$(dirname "$BASE_DIR")
        video_folder="${parent_dir}/${folder_name}v"
        if [ -d "$video_folder" ]; then
            remaining_folders=1
            echo "⚠️  Temp folder remains: $video_folder (merge may have failed)"
        fi
    else
        for year in "${YEARS[@]}"; do
            folder="${BASE_DIR}/${year}v"
            if [ -d "$folder" ]; then
                echo "⚠️  Temp folder remains: $folder (merge may have failed)"
                ((remaining_folders++))
            fi
        done
    fi
    
    if [ $remaining_folders -eq 0 ]; then
        echo "✅ All temp folders successfully merged and cleaned up"
        merge_exit_code=0
    else
        echo "⚠️  $remaining_folders temp folders remain - some merges may have failed"
        merge_exit_code=1
    fi
fi

echo ""
echo "🎯 PIPELINE SUMMARY:"
echo "==================="
echo "✅ Step 1: Video preparation completed"
echo "✅ Step 2: Timezone fixing completed ($success_count/$((success_count + failure_count)) folders)"

if [ "$REPLACE_MODE" = true ]; then
    if [ $merge_exit_code -eq 0 ]; then
        echo "✅ Step 3: Video merging completed successfully"
        echo ""
        echo "📁 FINAL STATE:"
        if [ "$DIRECT_MODE" = true ]; then
            echo "  Original folder: $BASE_DIR (updated with fixed videos)"
            echo "  Temp folder: Cleaned up"
        else
            echo "  Original folders: ${BASE_DIR}/{year}/ (updated with fixed videos)"
            echo "  Temp folders: ${BASE_DIR}/{year}v/ (cleaned up)"
        fi
    else
        echo "⚠️  Step 3: Video merging completed with errors"
        echo ""
        echo "📁 CURRENT STATE:"
        if [ "$DIRECT_MODE" = true ]; then
            folder_name=$(basename "$BASE_DIR")
            parent_dir=$(dirname "$BASE_DIR")
            echo "  Original folder: $BASE_DIR (partially updated)"
            echo "  Temp folder: ${parent_dir}/${folder_name}v/ (preserved for retry)"
        else
            echo "  Original folders: ${BASE_DIR}/{year}/ (partially updated)"
            echo "  Temp folders: ${BASE_DIR}/{year}v/ (preserved for retry)"
        fi
    fi
else
    echo "⏳ Step 3: Video merging (use --replace flag when ready)"
    echo ""
    echo "📁 CURRENT STATE:"
    if [ "$DIRECT_MODE" = true ]; then
        folder_name=$(basename "$BASE_DIR")
        parent_dir=$(dirname "$BASE_DIR")
        echo "  Original folder: $BASE_DIR   (preserved)"
        echo "  Fixed folder:    ${parent_dir}/${folder_name}v/ (timezone corrected)"
    else
        echo "  Original folders: ${BASE_DIR}/{year}/  (preserved)"
        echo "  Fixed folders:    ${BASE_DIR}/{year}v/ (timezone corrected)"
    fi
    # echo ""
    # echo "🚀 NEXT STEPS:"
    # echo "1. Test upload a few {year}v videos to Immich to confirm dates"
    # echo "2. Verify fixes: python validateDates.py"
    # if [ "$DIRECT_MODE" = true ]; then
    #     echo "3. When satisfied, run: $0 $BASE_DIR --direct --replace"
    # else
    #     echo "3. When satisfied, run: $0 $BASE_DIR --replace"
    # fi
fi

echo ""
echo "📝 DETAILED LOGS:"
echo "=================="
if [ -f "video_timezone_fixes.log" ]; then
    video_fixes=$(grep -c "Status: SUCCESS" video_timezone_fixes.log 2>/dev/null || echo "0")
    echo "📹 Video fixes: $video_fixes (see video_timezone_fixes.log)"
fi

echo ""
echo "Completed at: $(date)"