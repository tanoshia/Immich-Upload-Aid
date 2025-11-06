# Bugs / TODO
- Don't highlight the checksum as a difference (may be done?)
- What is the uploaded date here? Uploaded to Immich?
- If the "Photo Taken" / Create Date is different, highlight the *later* date as red
- If a duplicate pair / stack has differing datetimes, highlight either the Date aspect, or Time aspect if only one of these is different. For example: IMG_0240.jpg and IMG_0819.png have `Uploaded: Oct 22 2025 22:38:25` and `Uploaded: Oct 22 2025 22:34:36` respectively. In this case, only the `HH:MM:SS` should be red.
- Currently the File line generates as "File: IMG-{image_name}.{extension}" for an img, this should instead be "File: {image_name}.{extension}" but I'm not sure how the "IMG-" is prepended. The related line in immich_duplicate_manager.py may be `<div class="metadata-always"><strong>File:</strong> {metadata['filename']}</div>`. Tell me about the `{metadata['filename']}` formatting for an asset and if thats responsible for it. Ideally something like "File: ({filetype}) {image_name}.{extension}" would be more legible.


# Immich Duplicate Management Tools

This subfolder contains all tools related to duplicate detection and management for Immich.

## 🔧 Tools

### `immich_duplicate_manager.py`
**Main duplicate detection and review interface**
- Fetches duplicates from Immich's built-in detection
- Creates visual HTML interface for side-by-side review
- Smart difference highlighting (only shows what differs)
- Full-screen modal with zoom and navigation
- Keep/Delete buttons in modal for quick decisions

### `process_duplicate_decisions.py`
**Processes user decisions and creates deletion scripts**
- Takes JSON decisions from the review interface
- Maps to local file paths
- Creates safe deletion scripts with confirmations

### `find_duplicate_photos.py`
**Local duplicate detection (legacy)**
- Finds duplicates in local filesystem
- Useful for pre-upload cleanup

## 🚀 Quick Start

### **Recommended: Instant Lazy-Loading Workflow**
```bash
cd ./Immich-Upload-Aid/duplicates/
./start_duplicate_review.sh
```
**What happens:**
1. ⚡ **3 seconds**: Interface generates with lazy-loading placeholders
2. 🚀 **Immediately**: Server starts, click the link to begin reviewing
3. 🌐 **Progressive**: Images load as you scroll (no downloads needed)
4. 🔇 **Clean output**: Minimal logging for large collections

### **Manual Usage**
```bash
# Lazy-loading interface (recommended for large collections)
python duplicates/immich_duplicate_manager.py --live-thumbnails

# Downloaded thumbnails (works offline)
python duplicates/immich_duplicate_manager.py --max-thumbnails 100

# Fast analysis - no thumbnails
python duplicates/immich_duplicate_manager.py --skip-thumbnails

# Process decisions after review
python duplicates/process_duplicate_decisions.py decisions.json duplicates_data.json --execute
```

## 🎯 Key Features

### **Smart Interface**
- **Side-by-side layout**: Thumbnail + metadata for easy comparison
- **Core info always visible**: Filename, size, photo taken date
- **Difference highlighting**: Only differing values are highlighted
- **No clutter**: Checksums and identical metadata hidden

### **Enhanced Modal Review**
- **Full-screen modal**: Click any image to zoom
- **Asset navigation**: Left/Right arrows to switch between duplicates in same group
- **Group navigation**: Up/Down arrows to jump between different duplicate groups
- **Complete decision options**: Keep This, Delete This, Keep Both, Delete Both
- **Keyboard shortcuts**: Escape, Arrow keys for full navigation

### **Smart Detection**
- **Recent duplicates**: Highlights photos uploaded years after being taken
- **Orientation handling**: Ignores meaningless EXIF orientation differences
- **Resolution normalization**: Distinguishes real size differences from rotation
- **Meaningful differences**: Only shows orientation for actual 90° rotations

### **Performance**
- **Group-based thumbnails**: Reliable image loading for multiple groups
- **Configurable limits**: Control processing time vs thoroughness
- **Batch processing**: Handle large collections (986+ groups tested)
- **Resume capability**: Skip thumbnails for instant data analysis

## 📊 Usage Examples

### **Small Collections (downloaded thumbnails)**
```bash
python duplicates/immich_duplicate_manager.py --max-thumbnails 100
# Result: ~50 groups with downloaded thumbnails, works offline
```

### **Large Collections (live thumbnails) - RECOMMENDED**
```bash
python duplicates/immich_duplicate_manager.py --live-thumbnails
# Creates a local HTTP server that proxies thumbnails from Immich
# Run the generated server script, then open http://localhost:8000
# Result: All 986+ groups with images, no downloads needed
```

### **Data Analysis Only (no images)**
```bash
python duplicates/immich_duplicate_manager.py --skip-thumbnails
# Result: All groups with metadata only, instant processing
```

## 🔍 What You'll See

### **Always Visible (Blue Boxes)**
- **Filename**: Easy identification
- **File Size**: Quality comparison  
- **Photo Taken**: Original capture date (green)

### **Only When Different (Yellow Highlights)**
- **Upload dates**: Recent duplicates highlighted in red
- **Orientation**: Only meaningful rotations (90° CW/CCW)
- **Resolution**: Real size differences (not orientation flips)
- **Camera settings**: ISO, aperture, focal length differences
- **GPS data**: Location variations
- **File formats**: JPEG vs PNG, HEIC differences

### **Never Shown**
- **Checksums**: Always different, not useful for decisions
- **Identical metadata**: Reduces visual clutter
- **Minor orientation**: Ignores metadata-only differences

## 🎨 Interface Workflow

### **Quick Asset Selection (New!)**
**Single-click cycling through states:**
1. **First Click** → Mark for **Deletion** (red border, delete button highlighted)
2. **Second Click** → Mark to **Keep** (green border, keep button highlighted, others auto-deleted)
3. **Third Click** → **Reset** group (all assets return to neutral)

### **Traditional Button Workflow**
1. **Review Groups**: Side-by-side comparison with highlighted differences
2. **Click to Zoom**: Full-screen view with metadata and keyboard shortcuts
3. **Navigate**: Use arrow keys or buttons to move between assets/groups
4. **Make Decisions**: Use buttons or keyboard shortcuts
5. **Export**: Save decisions as JSON for processing
6. **Execute**: Generate and run deletion scripts safely

### **Keyboard Shortcuts (Modal View)**
| Key | Action |
|-----|--------|
| `Backspace` | Delete current asset |
| `Shift + Backspace` | Delete all assets in group |
| `Enter` | Keep current asset |
| `Shift + Enter` | Keep all assets in group |
| `←` `→` | Navigate between assets in group |
| `↑` `↓` | Navigate between groups |
| `Esc` | Close modal |

### **Visual Feedback**
- **Button Highlighting**: Active buttons get glowing borders and scale effects
- **Asset States**: 
  - 🟢 **Green border** = Keep (selected)
  - 🔴 **Red border** = Delete (to-delete)
  - ⚪ **Gray border** = Neutral (no decision)
- **Smart Group Logic**: Selecting "Keep" on one asset automatically marks others for deletion

## 🛡️ Safety Features

- **Visual confirmation**: See exactly what you're deleting
- **Metadata comparison**: Make informed decisions based on quality
- **Dry run by default**: Scripts created first, execution optional
- **Detailed logging**: Complete record of all actions
- **Backup recommendations**: Suggests making backups first

The interface efficiently handles large duplicate collections with smart highlighting, reliable thumbnails, and intuitive navigation for confident decision-making.