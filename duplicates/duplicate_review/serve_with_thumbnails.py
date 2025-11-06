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

# Configuration
IMMICH_SERVER = "http://192.168.5.21:2283"
API_KEY = "9FnAVhLDK0reWysm7sk45rjffar2Pas0Y3YeVoqg"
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
                print(f"Error proxying thumbnail: {e}")
                self.send_error(404, "Thumbnail not found")
        else:
            # Serve local files normally
            super().do_GET()

if __name__ == "__main__":
    # Change to the directory containing the HTML file
    os.chdir(Path(__file__).parent)
    
    with socketserver.TCPServer(("", PORT), ImmichProxyHandler) as httpd:
        print(f"🌐 Serving duplicate review interface at http://localhost:{PORT}")
        print(f"🔗 Proxying thumbnails from {IMMICH_SERVER}")
        print(f"📊 Open http://localhost:{PORT}/duplicate_review.html in your browser")
        print(f"⏹️  Press Ctrl+C to stop the server")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n🛑 Server stopped")
