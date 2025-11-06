
let decisions = {};
let groupsReviewed = 0;
let currentModalGroup = -1;
let currentModalAsset = -1;

function selectAsset(groupId, assetId) {
    // Visual feedback only
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    
    group.forEach(a => a.classList.remove('selected'));
    asset.classList.add('selected');
}

function keepAsset(groupId, assetId) {
    if (!decisions[groupId]) {
        decisions[groupId] = {};
        groupsReviewed++;
    }
    
    decisions[groupId][assetId] = 'keep';
    
    // Update visual state
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    group.forEach((asset, index) => {
        asset.classList.remove('selected', 'to-delete');
        if (index === assetId) {
            asset.classList.add('selected');
        } else {
            asset.classList.add('to-delete');
        }
    });
    
    updateProgress();
}

function deleteAsset(groupId, assetId) {
    if (!decisions[groupId]) {
        decisions[groupId] = {};
    }
    
    decisions[groupId][assetId] = 'delete';
    
    // Update visual state
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    asset.classList.remove('selected');
    asset.classList.add('to-delete');
    
    updateProgress();
}

function resetGroup(groupId) {
    delete decisions[groupId];
    
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    group.forEach(asset => {
        asset.classList.remove('selected', 'to-delete');
    });
    
    updateProgress();
}

function updateProgress() {
    const totalGroups = document.querySelectorAll('.duplicate-group').length;
    const reviewedGroups = Object.keys(decisions).length;
    
    document.getElementById('progress-info').textContent = 
        `Groups reviewed: ${reviewedGroups} / ${totalGroups}`;
}

function exportDecisions() {
    const blob = new Blob([JSON.stringify(decisions, null, 2)], 
        { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'duplicate_decisions.json';
    a.click();
    URL.revokeObjectURL(url);
    
    alert(`Exported decisions for ${Object.keys(decisions).length} groups`);
}

// Modal functions for zoomed image comparison
function openModal(groupId, assetId) {
    currentModalGroup = groupId;
    currentModalAsset = assetId;
    
    const modal = document.getElementById('imageModal');
    const modalImage = document.getElementById('modalImage');
    const modalInfo = document.getElementById('modalMetadata');
    
    // Get the thumbnail source and convert to full size if possible
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    const img = asset.querySelector('img');
    modalImage.src = img.src;
    
    // Get metadata from the asset - exclude buttons
    const assetContent = asset.querySelector('.asset-content');
    if (assetContent) {
        // Clone the content and remove buttons
        const contentClone = assetContent.cloneNode(true);
        const buttons = contentClone.querySelector('.buttons');
        if (buttons) {
            buttons.remove();
        }
        modalInfo.innerHTML = `<h4>Asset ${assetId + 1} of Group ${groupId + 1}</h4>${contentClone.innerHTML}`;
    } else {
        modalInfo.innerHTML = `<h4>Asset ${assetId + 1} of Group ${groupId + 1}</h4><p>No metadata available</p>`;
    }
    
    modal.style.display = 'block';
}

// Modal button functions
function keepAssetFromModal() {
    if (currentModalGroup !== -1 && currentModalAsset !== -1) {
        keepAsset(currentModalGroup, currentModalAsset);
        closeModal();
    }
}

function deleteAssetFromModal() {
    if (currentModalGroup !== -1 && currentModalAsset !== -1) {
        deleteAsset(currentModalGroup, currentModalAsset);
        closeModal();
    }
}

function keepBothFromModal() {
    if (currentModalGroup !== -1) {
        // Clear any existing decisions for this group
        delete decisions[currentModalGroup];
        
        // Remove visual states from all assets in group
        const group = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
        group.forEach(asset => {
            asset.classList.remove('selected', 'to-delete');
        });
        
        updateProgress();
        closeModal();
    }
}

function deleteBothFromModal() {
    if (currentModalGroup !== -1) {
        // Mark all assets in group for deletion
        const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
        
        if (!decisions[currentModalGroup]) {
            decisions[currentModalGroup] = {};
        }
        
        groupAssets.forEach((asset, index) => {
            decisions[currentModalGroup][index] = 'delete';
            asset.classList.remove('selected');
            asset.classList.add('to-delete');
        });
        
        updateProgress();
        closeModal();
    }
}

function nextGroup() {
    if (currentModalGroup !== -1) {
        const totalGroups = document.querySelectorAll('.duplicate-group').length;
        const nextGroupId = (currentModalGroup + 1) % totalGroups;
        
        // Find first asset in next group
        const nextGroupAssets = document.querySelectorAll(`#group-${nextGroupId} .asset`);
        if (nextGroupAssets.length > 0) {
            openModal(nextGroupId, 0);
        }
    }
}

function prevGroup() {
    if (currentModalGroup !== -1) {
        const totalGroups = document.querySelectorAll('.duplicate-group').length;
        const prevGroupId = currentModalGroup === 0 ? totalGroups - 1 : currentModalGroup - 1;
        
        // Find first asset in previous group
        const prevGroupAssets = document.querySelectorAll(`#group-${prevGroupId} .asset`);
        if (prevGroupAssets.length > 0) {
            openModal(prevGroupId, 0);
        }
    }
}

function closeModal() {
    document.getElementById('imageModal').style.display = 'none';
}

function nextImage() {
    if (currentModalGroup === -1) return;
    
    const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
    const nextAsset = (currentModalAsset + 1) % groupAssets.length;
    openModal(currentModalGroup, nextAsset);
}

function prevImage() {
    if (currentModalGroup === -1) return;
    
    const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
    const prevAsset = currentModalAsset === 0 ? groupAssets.length - 1 : currentModalAsset - 1;
    openModal(currentModalGroup, prevAsset);
}

// Close modal when clicking outside the image
window.onclick = function(event) {
    const modal = document.getElementById('imageModal');
    if (event.target === modal) {
        closeModal();
    }
}

// Keyboard navigation
document.addEventListener('keydown', function(event) {
    const modal = document.getElementById('imageModal');
    if (modal.style.display === 'block') {
        switch(event.key) {
            case 'Escape':
                closeModal();
                break;
            case 'ArrowLeft':
                prevImage();
                break;
            case 'ArrowRight':
                nextImage();
                break;
            case 'ArrowUp':
                prevGroup();
                break;
            case 'ArrowDown':
                nextGroup();
                break;
        }
    }
});
