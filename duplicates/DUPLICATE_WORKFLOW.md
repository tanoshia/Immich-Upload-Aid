# Immich Duplicate Management Workflow

Complete workflow for managing duplicates using Immich's detection with enhanced local review interface.

## Overview

1. **Immich Detection** - Uses Immich's perceptual hashing to find duplicates across years
2. **Enhanced Visual Review** - Side-by-side comparison with smart difference highlighting
3. **Modal Zoom Review** - Full-screen comparison with navigation and decision buttons
4. **Decision Export** - Save keep/delete choices as JSON
5. **Safe Local Execution** - Generate and run deletion scripts on local filesystem

## Prerequisites

- Immich server running with API access
- API key with read permissions
- Local file paths accessible (same structure as Immich)
- Python 3.7+ with `requests`, `tqdm` libraries

## Step 1: Setup Authentication

### Option A: Use auth.yml (Recommended)

1. Create the auth file directory:
   ```bash
   mkdir -p ~/.config/immich
   ```

2. Create `~/.config/immich/auth.yml`:
   ```yaml
   url: http://your-immich-server:2283
   key: your-api-key-here
   ```

3. Get your API key:
   - Log into Immich web interface
   - Go to Account Settings → API Keys
   - Create a new API key
   - Copy the key into auth.yml

### Option B: Command Line Arguments

You can also provide server and API key directly via command line arguments (see examples below).

## Step 2: Run Duplicate Detection

```bash
# Basic usage (uses ~/.config/immich/auth.yml)
python Immich-Upload-Aid/immich_duplicate_manager.py

# Custom output directory
python Immich-Upload-Aid/immich_duplicate_manager.py --output-dir my_duplicate_review

# Override auth.yml with command line arguments
python Immich-Upload-Aid/immich_duplicate_manager.py \
  --server http://your-immich-server:2283 \
  --api-key YOUR_API_KEY_HERE
```

This will:
- Connect to Immich and fetch duplicate detection results
- Download thumbnails for visual comparison
- Create an HTML interface in `duplicate_review/` folder
- Generate `duplicates_data.json` with all metadata

## Step 3: Review Duplicates Visually

1. Open `duplicate_review/duplicate_review.html` in your browser
2. For each duplicate group:
   - Compare images side-by-side
   - Review metadata (file size, camera info, GPS, etc.)
   - Click "Keep This" on the version you want to preserve
   - The other files will be marked for deletion
3. Export your decisions as JSON when done

## Step 4: Process Decisions

```bash
# Create deletion scripts (safe - no actual deletions)
python Immich-Upload-Aid/process_duplicate_decisions.py \
  duplicate_decisions.json \
  duplicate_review/duplicates_data.json

# Execute deletions with confirmations
python Immich-Upload-Aid/process_duplicate_decisions.py \
  duplicate_decisions.json \
  duplicate_review/duplicates_data.json \
  --execute

# Execute all deletions without individual confirmations
python Immich-Upload-Aid/process_duplicate_decisions.py \
  duplicate_decisions.json \
  duplicate_review/duplicates_data.json \
  --execute --no-confirm
```

This will:
- Map your decisions to local file paths
- Create `delete_duplicates.sh` script
- Generate `duplicate_summary.txt` report
- Optionally execute deletions with safety checks

## Step 5: Execute Deletions

```bash
# Review what will be deleted
cat duplicate_summary.txt

# Execute the deletion script
bash delete_duplicates.sh

# Check the results
cat duplicate_deletion_log.txt
```

## Safety Features

- **Visual Review**: See exactly what you're deleting
- **Metadata Comparison**: Make informed decisions based on file quality
- **Dry Run by Default**: Scripts created first, execution is optional
- **Confirmations**: Individual file confirmation prompts
- **Detailed Logging**: Complete record of all actions
- **Backup Recommendations**: Suggests making backups first

## What Immich Detects

Immich's duplicate detection can find:
- ✅ Same photo saved multiple times across years
- ✅ Social media downloads vs originals
- ✅ Different compression levels of same image
- ✅ Screenshots vs original photos
- ✅ Edited versions that are very similar to originals

## File Organization Tips

For best results, ensure your local file structure matches what Immich expects:
- Use consistent folder structures
- Keep original filenames when possible
- Ensure Immich has scanned all your photos

## Troubleshooting

### "No duplicates found"
- Check that Immich has finished scanning your library
- Verify duplicate detection is enabled in Immich settings
- Try running Immich's duplicate detection manually first

### "Local file not found"
- Ensure your local file paths match Immich's expectations
- Check that files haven't been moved since Immich scan
- Verify file permissions allow access

### API Connection Issues
- Verify server URL is correct (include http/https)
- Check API key has proper permissions
- Ensure Immich server is accessible from your machine

## Advanced Usage

### Custom File Path Mapping

If your local file structure differs from Immich's paths, modify the `get_local_path()` function in `immich_duplicate_manager.py`:

```python
def get_local_path(self, asset_info):
    """Custom path mapping logic"""
    immich_path = asset_info.get('originalPath', '')
    
    # Example: Convert Immich paths to your local structure
    if immich_path.startswith('/immich/library/'):
        return immich_path.replace('/immich/library/', '/home/user/Photos/')
    
    return immich_path
```

### Batch Processing

For large collections, you can process duplicates in batches:

1. Use `--output-dir batch1`, `--output-dir batch2`, etc.
2. Review each batch separately
3. Combine decisions files if needed

## Integration with Other Scripts

This duplicate workflow complements the other scripts in this toolkit:

- Run `fix_photo_timezones.py` first to ensure proper metadata
- Use `fix_unix_epoch_simple.py` to fix timestamp issues
- Upload cleaned photos with proper timezone data to Immich

## Example Complete Workflow

```bash
# 1. Fix any timezone/timestamp issues first
python Immich-Upload-Aid/fix_photo_timezones.py ./Photos --replace

# 2. Upload to Immich (let it scan and detect duplicates)
# ... upload process ...

# 3. Run duplicate detection and review
python Immich-Upload-Aid/immich_duplicate_manager.py

# 4. Review in browser and export decisions
# Open duplicate_review/duplicate_review.html

# 5. Process decisions and create deletion scripts
python Immich-Upload-Aid/process_duplicate_decisions.py \
  duplicate_decisions.json \
  duplicate_review/duplicates_data.json

# 6. Review and execute
cat duplicate_summary.txt
bash delete_duplicates.sh
```

This workflow gives you the power of Immich's detection with the control of manual review and local file management!