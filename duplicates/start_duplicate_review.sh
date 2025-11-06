#!/bin/bash

# Immich Duplicate Review Launcher
# This script generates the duplicate interface and starts the local server

set -e  # Exit on any error

echo "🔍 Starting Immich Duplicate Review..."
echo "=================================="

# Check if required files exist
if [ ! -f "immich_duplicate_manager.py" ]; then
    echo "❌ Error: immich_duplicate_manager.py not found"
    echo "   Make sure you're running this from the duplicates directory"
    exit 1
fi

if [ ! -f "../duplicate_review/serve_with_thumbnails.py" ]; then
    echo "❌ Error: ../duplicate_review/serve_with_thumbnails.py not found"
    echo "   Make sure the duplicate_review directory exists"
    exit 1
fi

# Step 1: Generate the duplicate interface with lazy loading (fast)
echo "📊 Step 1: Generating lazy-loading interface..."
python immich_duplicate_manager.py --live-thumbnails

if [ $? -ne 0 ]; then
    echo "❌ Failed to generate duplicate interface"
    exit 1
fi

echo "✅ Lazy-loading interface generated successfully"

# Step 2: Start the server immediately
echo ""
echo "🚀 Step 2: Starting local server..."
echo "   Server will proxy thumbnails from Immich as you scroll"
echo ""

# Change to the duplicate_review directory and start the server
cd ../duplicate_review

echo "🌐 Server starting at: http://localhost:8000"
echo "📱 Click here to open: http://localhost:8000/duplicate_review.html"
echo ""
echo "💡 Tips:"
echo "   • ⚡ Interface loads instantly - images appear as you scroll"
echo "   • 🔇 Reduced logging for large collections (>10 groups)"
echo "   • 🌐 Live thumbnails from Immich server (no downloads needed)"
echo "   • ⏹️  Use Ctrl+C to stop the server when done"
echo ""
echo "=================================="

# Determine if we should use quiet mode (for large collections)
TOTAL_GROUPS=$(grep -c "Duplicate Group" ../duplicate_review/duplicate_review.html 2>/dev/null || echo "0")

if [ "$TOTAL_GROUPS" -gt 10 ]; then
    echo "🔇 Large collection detected ($TOTAL_GROUPS groups) - using quiet mode"
    python serve_with_thumbnails.py --quiet
else
    python serve_with_thumbnails.py
fi