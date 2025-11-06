# Immich Duplicate Management - AI Knowledge Base

**Purpose**: This document serves as a comprehensive knowledge base for AI agents working on the Immich duplicate management project. It contains project context, technical details, recent changes, and future goals. Keep this document updated with any changes made to this project.

**Last Updated**: November 5, 2025 5:55 PST

---

## 🎯 PROJECT OVERVIEW

### **Core Mission**
Build a sophisticated duplicate photo management system for Immich that provides:
- Visual side-by-side comparison of duplicates
- Smart metadata analysis and difference highlighting
- Efficient workflow for large collections (986+ duplicate groups tested)
- Multiple interaction methods (click, keyboard, buttons)
- Progressive loading for instant access

### **Key Principles**
1. **User Experience First**: Instant access, smooth interactions, clear visual feedback
2. **Performance**: Handle large collections without overwhelming the user or system
3. **Safety**: Visual confirmation before any destructive actions
4. **Flexibility**: Multiple workflows to suit different user preferences

---

## 🏗️ CURRENT ARCHITECTURE

### **Directory Structure**
```
./Immich-Upload-Aid/
├── duplicates/                          # 🔍 Core duplicate detection & management
│   ├── immich_duplicate_manager.py      # Main script - fetches duplicates, generates interface
│   ├── start_duplicate_review.sh        # 🚀 One-command launcher (RECOMMENDED)
│   ├── process_duplicate_decisions.py   # Processes user decisions into deletion scripts
│   ├── find_duplicate_photos.py         # Legacy local filesystem duplicate detection
│   └── README.md                        # User documentation
│
└── duplicate_review/                    # 🌐 Web interface & server (CLEANED UP v1.1.3)
    ├── duplicate_review.html            # Main review interface with lazy loading
    ├── serve_with_thumbnails.py         # Local server with Immich API proxy
    ├── review.js                        # JavaScript for interactions and keyboard shortcuts
    ├── duplicates_data.json             # Generated duplicate data
    └── thumbnails/                      # Downloaded thumbnails (optional)
```

**Note**: Removed duplicate `./duplicates/duplicate_review/` directory that was causing conflicts.

### **Workflow Architecture**
1. **Detection**: `immich_duplicate_manager.py` fetches duplicates from Immich API
2. **Interface Generation**: Creates HTML with lazy-loading placeholders (3 seconds)
3. **Server**: `serve_with_thumbnails.py` proxies Immich API to avoid CORS
4. **Progressive Loading**: Images load as user scrolls (Intersection Observer)
5. **Decision Making**: Multiple interaction methods for user choices
6. **Export**: JSON decisions for processing into deletion scripts

---

## 🚀 RECENT MAJOR CHANGES (November 2025)

### **Performance Revolution**
**Problem**: Original workflow downloaded all thumbnails before starting server (minutes of waiting)
**Solution**: Lazy-loading workflow with instant interface generation
- ⚡ **3-second interface generation** with placeholders
- 🚀 **Immediate server start** - user can begin reviewing instantly
- 🌐 **Progressive image loading** as user scrolls (Intersection Observer with 200% rootMargin)
- 🔇 **Smart logging** - quiet mode for large collections (>10 groups)

### **Enhanced User Interactions**
**Single-Click Asset Cycling**:
1. **First Click** → Delete (red border, delete button highlighted)
2. **Second Click** → Keep (green border, keep button highlighted, others auto-deleted)
3. **Third Click** → Reset group (all neutral)

**Modal Keyboard Shortcuts**:
- `Delete` → Delete current asset
- `Shift + Delete` → Delete all in group
- `Enter` → Keep current asset  
- `Shift + Enter` → Keep all in group
- Arrow keys → Navigate assets/groups
- `Esc` → Close modal

### **Visual Improvements**
- **Button highlighting** with glowing borders and scale effects
- **Keyboard shortcuts help** displayed in modal sidebar
- **Improved modal layout** - sidebar with info/buttons, separate image area
- **Smart visual feedback** for all interaction states

---

## 🔧 TECHNICAL IMPLEMENTATION DETAILS

### **Lazy Loading System**
```javascript
// Intersection Observer with 200% rootMargin = ~100 images worth of preloading
const imageObserver = new IntersectionObserver((entries, observer) => {
    // Load images when within 200% of viewport
}, {
    rootMargin: '200% 0px 200% 0px',
    threshold: 0.01
});
```

### **Server Logging Management**
```python
# Automatic quiet mode detection for large collections
TOTAL_GROUPS=$(grep -c "Duplicate Group" ../duplicate_review/duplicate_review.html 2>/dev/null || echo "0")
if [ "$TOTAL_GROUPS" -gt 10 ]; then
    python serve_with_thumbnails.py --quiet  # Shows progress every 50 requests
else
    python serve_with_thumbnails.py          # Normal logging
fi
```

### **Modal Layout Architecture**
```css
.modal-content {
    display: grid;
    grid-template-columns: 300px 1fr;  /* Sidebar + Image area */
    gap: 20px;
}
```

### **State Management**
```javascript
// decisions object structure:
// decisions[groupId][assetId] = 'keep' | 'delete'
// Visual states: 'selected' (keep), 'to-delete' (delete), neutral (no class)
```

---

## 🎨 USER EXPERIENCE DESIGN

### **Interface Philosophy**
- **Instant Feedback**: Every action has immediate visual response
- **Progressive Enhancement**: Interface works immediately, images enhance as they load
- **Multiple Workflows**: Accommodate different user preferences and speeds
- **Clear Visual Hierarchy**: Important info always visible, differences highlighted

### **Metadata Display Strategy**
**Always Visible (Blue boxes)**:
- Filename, file size, photo taken date
- Core information needed for every decision

**Only When Different (Yellow highlights)**:
- Upload dates, orientation, resolution, camera settings
- Reduces visual clutter, focuses attention on differences

**Never Shown**:
- Checksums (always different), identical metadata
- Keeps interface clean and decision-focused

### **Color Coding System**
- 🟢 **Green**: Keep decisions, original dates, positive states
- 🔴 **Red**: Delete decisions, recent duplicates, warning states  
- 🟡 **Yellow**: Differences that need attention
- 🔵 **Blue**: Always-visible core information
- ⚪ **Gray**: Neutral states, less important information

---

## 🐛 KNOWN ISSUES & FUTURE IMPROVEMENTS

### **Current Issues**
1. **Filename Display**: Shows "IMG-{filename}" instead of just "{filename}"
   - Location: `immich_duplicate_manager.py` metadata formatting
   - Goal: Show "File: ({filetype}) {filename}" for better readability

2. **Date Highlighting Logic**: 
   - Should highlight *later* upload dates as red (recent duplicates)
   - Should highlight only differing time components (HH:MM:SS vs full date)

3. **Checksum Highlighting**: May still show checksums as differences (should be hidden)

### **Planned Enhancements**
1. **Smart Date Analysis**: Better logic for highlighting meaningful date differences
2. **File Type Integration**: Show file types more prominently in decisions
3. **Batch Operations**: Select multiple groups for bulk operations
4. **Undo System**: Allow reverting decisions before export
5. **Preview Mode**: Show what will be deleted before generating scripts

---

## 📊 PERFORMANCE METRICS

### **Tested Scale**
- **986 duplicate groups** (~2000 images) - working smoothly
- **3-second interface generation** (vs previous minutes)
- **200% rootMargin** = ~100 images preloaded ahead/behind scroll position
- **50-request logging intervals** for large collections

### **Memory Efficiency**
- **No bulk downloads**: Images loaded on-demand from Immich server
- **Intersection Observer cleanup**: Stops observing loaded images
- **Progressive enhancement**: Interface functional before images load

---

## 🔄 DEVELOPMENT PATTERNS

### **Code Organization Principles**
1. **Separation of Concerns**: Detection logic separate from UI, server separate from interface
2. **Progressive Enhancement**: Core functionality works without JavaScript enhancements
3. **Graceful Degradation**: Fallbacks for failed image loads, network issues
4. **User-Centric Design**: Every feature designed around actual user workflows

### **Testing Approach**
- **Large Collection Testing**: Always test with 986+ groups
- **Network Simulation**: Test with slow connections, failed requests
- **User Workflow Testing**: Test complete end-to-end user journeys
- **Cross-Browser Compatibility**: Ensure modern browser features work consistently

---

## 🎯 STRATEGIC GOALS

### **Short-Term (Next Sessions)**
1. Fix filename display formatting
2. Improve date highlighting logic
3. Enhance file type display
4. Add undo functionality

### **Medium-Term**
1. Batch operations for multiple groups
2. Advanced filtering and sorting
3. Integration with Immich's native duplicate management
4. Mobile-responsive design improvements

### **Long-Term Vision**
1. **AI-Assisted Decisions**: Smart recommendations based on metadata analysis
2. **Integration Hub**: Central place for all Immich management tools
3. **Community Features**: Share decision patterns, best practices
4. **Advanced Analytics**: Duplicate patterns, storage optimization insights

---

## 💡 KEY INSIGHTS FOR AI AGENTS

### **User Behavior Patterns**
- Users prefer **instant access** over perfect initial loading
- **Visual feedback** is crucial for confidence in destructive operations
- **Multiple interaction methods** accommodate different user preferences and speeds
- **Progressive disclosure** works better than overwhelming with all options

### **Technical Lessons**
- **Lazy loading** with generous preload margins provides smooth UX
- **CSS Grid** is excellent for complex modal layouts
- **Intersection Observer** is more efficient than scroll event listeners
- **State management** in JavaScript should mirror visual states exactly

### **Project Context**
- This is a **personal tool** for managing large photo collections
- **Safety and visual confirmation** are more important than speed of execution
- **Flexibility** in workflows is valued over opinionated single approaches
- **Documentation** should serve both users and future AI agents

---

## 📝 CHANGE LOG

### **November 5, 2025**
- ✅ Implemented lazy-loading workflow with instant interface generation
- ✅ Added modal keyboard shortcuts (Delete, Shift+Delete, Enter, Shift+Enter)
- ✅ Enhanced single-click asset cycling behavior
- ✅ Improved modal layout with sidebar and keyboard shortcuts help
- ✅ Added smart server logging with quiet mode for large collections
- ✅ Updated comprehensive documentation in README.md
- ✅ Created this AI knowledge base document
- ✅ **Added version numbering system** - Starting at v1.1.0, displayed in title, header, and bottom corner
- ✅ **Fixed modal button highlighting** - Consistent with main page style, toggle support, fixed Keep Both logic (v1.1.2)
- ✅ **Cleaned up duplicate directories** - Removed outdated `./duplicates/duplicate_review/`, kept main `./duplicate_review/` (v1.1.3)
- ✅ **Changed Delete key to Backspace** - Updated keyboard shortcuts and documentation (v1.1.4)
- ✅ **"Keep Both" highlighted by default** - Safe default state when no decisions made (v1.1.5)

### **Previous Development**
- ✅ Core duplicate detection integration with Immich API
- ✅ Visual side-by-side comparison interface
- ✅ Smart metadata difference highlighting
- ✅ Modal zoom view with navigation
- ✅ Decision export system
- ✅ Local server with CORS proxy for Immich API

---

**Note for Future AI Agents**: This document should be updated with each significant change or insight. It serves as the primary context transfer mechanism between sessions and should capture both technical implementation details and user experience insights.