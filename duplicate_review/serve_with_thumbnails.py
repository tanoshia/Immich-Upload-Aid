#!/usr/bin/env python3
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
import sys
import logging

# Configuration
IMMICH_SERVER = "http://192.168.5.21:2283"
API_KEY = "9FnAVhLDK0reWysm7sk45rjffar2Pas0Y3YeVoqg"
PORT = 8000

class QuietImmichProxyHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, quiet=False, **kwargs):
        self.quiet = quiet
        self.request_count = 0
        super().__init__(*args, **kwargs)
    
    def log_message(self, format, *args):
        """Override to reduce logging noise"""
        if self.quiet:
            self.request_count += 1
            # Only show progress every 50 requests for large collections
            if self.request_count % 50 == 0:
                print(f"📸 Loaded {self.request_count} thumbnails...")
        else:
            # Normal logging
            super().log_message(format, *args)
    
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
                if not self.quiet:
                    print(f"Error proxying thumbnail: {e}")
                self.send_error(404, "Thumbnail not found")
        else:
            # Serve local files normally
            super().do_GET()

def create_handler_class(quiet=False):
    """Create handler class with quiet mode setting"""
    class ConfiguredHandler(QuietImmichProxyHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, quiet=quiet, **kwargs)
    return ConfiguredHandler

if __name__ == "__main__":
    # Check for quiet mode argument
    quiet_mode = "--quiet" in sys.argv or len(sys.argv) > 1
    
    # Change to the directory containing the HTML file
    os.chdir(Path(__file__).parent)
    
    # Create handler with appropriate logging level
    handler_class = create_handler_class(quiet=quiet_mode)
    
    with socketserver.TCPServer(("", PORT), handler_class) as httpd:
        print(f"🌐 Serving duplicate review interface at http://localhost:{PORT}")
        print(f"🔗 Proxying thumbnails from {IMMICH_SERVER}")
        print(f"📊 Click here to open: http://localhost:{PORT}/duplicate_review.html")
        if quiet_mode:
            print(f"🔇 Quiet mode: Reduced logging for large collections")
        print(f"⏹️  Press Ctrl+C to stop the server")
        print()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n🛑 Server stopped")
