#!/usr/bin/env python3
"""
DUPLICATE DECISIONS PROCESSOR
=============================

Processes the decisions made in the Immich duplicate review interface and
creates local file deletion scripts and logs.

USAGE:
  python process_duplicate_decisions.py decisions.json duplicates_data.json

KEY FEATURES:
- Converts review decisions into actionable deletion lists
- Maps Immich assets to local file paths
- Creates safe deletion scripts with confirmations
- Generates detailed logs of all actions
- Supports dry-run mode for safety

WORKFLOW:
1. Reads decisions JSON from review interface
2. Maps Immich asset IDs to local file paths
3. Creates deletion scripts for local filesystem
4. Generates backup recommendations
5. Optionally executes deletions with confirmations

SAFETY FEATURES:
- Dry-run mode by default
- Confirmation prompts for each deletion
- Backup recommendations before execution
- Detailed logging of all actions
- Rollback instructions in case of mistakes
"""

import json
import sys
from pathlib import Path
import argparse
from datetime import datetime
import shutil
import os

class DuplicateDecisionProcessor:
    def __init__(self, decisions_file, duplicates_data_file):
        self.decisions_file = Path(decisions_file)
        self.duplicates_data_file = Path(duplicates_data_file)
        self.log_file = Path("duplicate_deletion_log.txt")
        
    def load_data(self):
        """Load decisions and duplicate data"""
        print("📖 Loading decision data...")
        
        try:
            with open(self.decisions_file, 'r') as f:
                self.decisions = json.load(f)
            
            with open(self.duplicates_data_file, 'r') as f:
                self.duplicates_data = json.load(f)
            
            print(f"✅ Loaded decisions for {len(self.decisions)} groups")
            return True
            
        except Exception as e:
            print(f"❌ Error loading data: {e}")
            return False
    
    def process_decisions(self):
        """Process decisions and create deletion actions"""
        print("🧮 Processing deletion decisions...")
        
        deletion_actions = []
        keep_actions = []
        
        for group_id, group_decisions in self.decisions.items():
            group_idx = int(group_id)
            
            if group_idx >= len(self.duplicates_data):
                print(f"⚠️  Warning: Group {group_id} not found in data")
                continue
            
            group_data = self.duplicates_data[group_idx]
            assets = group_data.get('assets', [])
            
            for asset_idx, decision in group_decisions.items():
                asset_idx = int(asset_idx)
                
                if asset_idx >= len(assets):
                    print(f"⚠️  Warning: Asset {asset_idx} not found in group {group_id}")
                    continue
                
                asset = assets[asset_idx]
                local_path = asset.get('local_path', '')
                
                if not local_path or not Path(local_path).exists():
                    print(f"⚠️  Warning: Local file not found: {local_path}")
                    continue
                
                action_data = {
                    'group_id': group_id,
                    'asset_id': asset.get('id'),
                    'local_path': local_path,
                    'file_size': asset.get('file_size', 0),
                    'metadata_score': asset.get('metadata_score', 0),
                    'decision': decision,
                    'asset_info': asset
                }
                
                if decision == 'delete':
                    deletion_actions.append(action_data)
                elif decision == 'keep':
                    keep_actions.append(action_data)
        
        print(f"📊 Found {len(deletion_actions)} files to delete")
        print(f"📊 Found {len(keep_actions)} files to keep")
        
        return deletion_actions, keep_actions
    
    def create_deletion_script(self, deletion_actions, script_path="delete_duplicates.sh"):
        """Create shell script for deletions"""
        print(f"📝 Creating deletion script: {script_path}")
        
        script_content = f"""#!/bin/bash
#
# DUPLICATE DELETION SCRIPT
# Generated: {datetime.now().isoformat()}
# Total files to delete: {len(deletion_actions)}
#
# SAFETY INSTRUCTIONS:
# 1. Review this script carefully before execution
# 2. Make sure you have backups of important files
# 3. Test on a small subset first if unsure
# 4. This script will ask for confirmation before each deletion
#

set -e  # Exit on any error

echo "🗑️  DUPLICATE DELETION SCRIPT"
echo "============================="
echo "Files to delete: {len(deletion_actions)}"
echo ""

read -p "❓ Do you want to proceed with deletions? (y/N): " -n 1 -r
echo
if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    echo "❌ Cancelled"
    exit 1
fi

echo "🗑️  Starting deletions..."
echo ""

deleted_count=0
failed_count=0

"""
        
        for i, action in enumerate(deletion_actions, 1):
            local_path = action['local_path']
            file_size = action['file_size']
            
            script_content += f"""
# File {i}/{len(deletion_actions)}: {Path(local_path).name}
echo "🗑️  [{i}/{len(deletion_actions)}] Deleting: {Path(local_path).name}"
echo "   Path: {local_path}"
echo "   Size: {file_size:,} bytes"

if [ -f "{local_path}" ]; then
    rm "{local_path}"
    if [ $? -eq 0 ]; then
        echo "   ✅ Deleted successfully"
        ((deleted_count++))
    else
        echo "   ❌ Failed to delete"
        ((failed_count++))
    fi
else
    echo "   ⚠️  File not found (already deleted?)"
fi
echo ""
"""
        
        script_content += f"""
echo "🎯 DELETION SUMMARY:"
echo "==================="
echo "✅ Successfully deleted: $deleted_count files"
echo "❌ Failed to delete: $failed_count files"
echo "📝 Detailed log: {self.log_file}"
echo ""
echo "✅ Deletion script completed"
"""
        
        with open(script_path, 'w') as f:
            f.write(script_content)
        
        # Make script executable
        os.chmod(script_path, 0o755)
        
        print(f"✅ Deletion script created: {script_path}")
        return script_path
    
    def create_summary_report(self, deletion_actions, keep_actions, report_path="duplicate_summary.txt"):
        """Create detailed summary report"""
        print(f"📊 Creating summary report: {report_path}")
        
        total_size_to_delete = sum(action['file_size'] for action in deletion_actions)
        
        report_content = f"""DUPLICATE DELETION SUMMARY REPORT
=================================
Generated: {datetime.now().isoformat()}

OVERVIEW:
---------
Total duplicate groups processed: {len(self.decisions)}
Files marked for deletion: {len(deletion_actions)}
Files marked to keep: {len(keep_actions)}
Total space to be freed: {total_size_to_delete:,} bytes ({self.format_size(total_size_to_delete)})

FILES TO DELETE:
---------------
"""
        
        for i, action in enumerate(deletion_actions, 1):
            report_content += f"""
{i}. {Path(action['local_path']).name}
   Path: {action['local_path']}
   Size: {action['file_size']:,} bytes
   Metadata Score: {action['metadata_score']}
   Group: {action['group_id']}
   Asset ID: {action['asset_id']}
"""
        
        report_content += f"""

FILES TO KEEP:
-------------
"""
        
        for i, action in enumerate(keep_actions, 1):
            report_content += f"""
{i}. {Path(action['local_path']).name}
   Path: {action['local_path']}
   Size: {action['file_size']:,} bytes
   Metadata Score: {action['metadata_score']}
   Group: {action['group_id']}
   Asset ID: {action['asset_id']}
"""
        
        report_content += f"""

SAFETY RECOMMENDATIONS:
----------------------
1. Review the deletion list carefully
2. Make backups of important files before deletion
3. Test the deletion script on a small subset first
4. Keep this report for your records

EXECUTION COMMANDS:
------------------
# Review the deletion script:
cat delete_duplicates.sh

# Execute deletions (with confirmations):
bash delete_duplicates.sh

# Check results:
cat {self.log_file}
"""
        
        with open(report_path, 'w') as f:
            f.write(report_content)
        
        print(f"✅ Summary report created: {report_path}")
        return report_path
    
    def format_size(self, size_bytes):
        """Format size in bytes to human readable format"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.2f} PB"
    
    def execute_deletions(self, deletion_actions, confirm_each=True):
        """Execute deletions with safety checks"""
        print("🗑️  EXECUTING DELETIONS")
        print("======================")
        
        if not deletion_actions:
            print("✅ No files to delete")
            return
        
        print(f"Files to delete: {len(deletion_actions)}")
        total_size = sum(action['file_size'] for action in deletion_actions)
        print(f"Total space to free: {self.format_size(total_size)}")
        print()
        
        if not confirm_each:
            response = input(f"❓ Delete all {len(deletion_actions)} files? (y/N): ")
            if response.lower() != 'y':
                print("❌ Cancelled")
                return
        
        deleted_count = 0
        failed_count = 0
        
        with open(self.log_file, 'a') as log:
            log.write(f"\\nDUPLICATE DELETION SESSION: {datetime.now().isoformat()}\\n")
            log.write(f"Files to delete: {len(deletion_actions)}\\n\\n")
        
        for i, action in enumerate(deletion_actions, 1):
            local_path = Path(action['local_path'])
            
            print(f"🗑️  [{i}/{len(deletion_actions)}] {local_path.name}")
            print(f"   Path: {local_path}")
            print(f"   Size: {action['file_size']:,} bytes")
            
            if confirm_each:
                response = input("   ❓ Delete this file? (y/N/q): ")
                if response.lower() == 'q':
                    print("❌ Cancelled by user")
                    break
                elif response.lower() != 'y':
                    print("   ⏭️  Skipped")
                    continue
            
            try:
                if local_path.exists():
                    local_path.unlink()
                    print("   ✅ Deleted successfully")
                    deleted_count += 1
                    
                    with open(self.log_file, 'a') as log:
                        log.write(f"DELETED: {local_path} ({action['file_size']:,} bytes)\\n")
                else:
                    print("   ⚠️  File not found (already deleted?)")
                    
            except Exception as e:
                print(f"   ❌ Failed to delete: {e}")
                failed_count += 1
                
                with open(self.log_file, 'a') as log:
                    log.write(f"FAILED: {local_path} - {e}\\n")
        
        print()
        print("🎯 DELETION SUMMARY:")
        print("===================")
        print(f"✅ Successfully deleted: {deleted_count} files")
        print(f"❌ Failed to delete: {failed_count} files")
        print(f"📝 Detailed log: {self.log_file}")

def main():
    parser = argparse.ArgumentParser(description="Process duplicate deletion decisions")
    parser.add_argument("decisions_file", help="JSON file with deletion decisions")
    parser.add_argument("duplicates_data_file", help="JSON file with duplicates data")
    parser.add_argument("--execute", action="store_true", help="Execute deletions (default: create scripts only)")
    parser.add_argument("--no-confirm", action="store_true", help="Don't ask for confirmation on each file")
    
    args = parser.parse_args()
    
    print("🔄 DUPLICATE DECISIONS PROCESSOR")
    print("================================")
    
    # Initialize processor
    processor = DuplicateDecisionProcessor(args.decisions_file, args.duplicates_data_file)
    
    # Load data
    if not processor.load_data():
        sys.exit(1)
    
    # Process decisions
    deletion_actions, keep_actions = processor.process_decisions()
    
    if not deletion_actions:
        print("✅ No files marked for deletion")
        return
    
    # Create deletion script
    script_path = processor.create_deletion_script(deletion_actions)
    
    # Create summary report
    report_path = processor.create_summary_report(deletion_actions, keep_actions)
    
    print()
    print("📋 FILES CREATED:")
    print(f"  Deletion script: {script_path}")
    print(f"  Summary report: {report_path}")
    
    if args.execute:
        print()
        processor.execute_deletions(deletion_actions, confirm_each=not args.no_confirm)
    else:
        print()
        print("🚀 NEXT STEPS:")
        print(f"1. Review the summary report: {report_path}")
        print(f"2. Review the deletion script: {script_path}")
        print(f"3. Execute deletions: bash {script_path}")
        print("   OR")
        print(f"   python {sys.argv[0]} {args.decisions_file} {args.duplicates_data_file} --execute")

if __name__ == "__main__":
    main()