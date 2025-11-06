
let decisions = {};
let groupsReviewed = 0;
let currentModalGroup = -1;
let currentModalAsset = -1;

function selectAsset(groupId, assetId) {
    // Cycle through states: none -> delete -> keep -> none
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    const keepBtn = asset.querySelector('.btn-keep');
    const deleteBtn = asset.querySelector('.btn-delete');

    // Initialize decisions if needed
    if (!decisions[groupId]) {
        decisions[groupId] = {};
    }

    const currentState = decisions[groupId][assetId] || 'none';

    // Clear all button highlights first
    keepBtn.classList.remove('btn-highlighted');
    deleteBtn.classList.remove('btn-highlighted');
    asset.classList.remove('selected', 'to-delete');

    if (currentState === 'none') {
        // First click: Mark for deletion
        decisions[groupId][assetId] = 'delete';
        asset.classList.add('to-delete');
        deleteBtn.classList.add('btn-highlighted');
    } else if (currentState === 'delete') {
        // Second click: Mark to keep
        decisions[groupId][assetId] = 'keep';
        asset.classList.add('selected');
        keepBtn.classList.add('btn-highlighted');

        // Mark other assets in group for deletion
        const group = document.querySelectorAll(`#group-${groupId} .asset`);
        group.forEach((otherAsset, index) => {
            if (index !== assetId) {
                const otherKeepBtn = otherAsset.querySelector('.btn-keep');
                const otherDeleteBtn = otherAsset.querySelector('.btn-delete');
                otherKeepBtn.classList.remove('btn-highlighted');
                otherDeleteBtn.classList.remove('btn-highlighted');
                otherAsset.classList.remove('selected');
                otherAsset.classList.add('to-delete');
                decisions[groupId][index] = 'delete';
            }
        });
    } else if (currentState === 'keep') {
        // Third click: Reset to none
        delete decisions[groupId][assetId];

        // Reset all assets in group
        const group = document.querySelectorAll(`#group-${groupId} .asset`);
        group.forEach((otherAsset, index) => {
            const otherKeepBtn = otherAsset.querySelector('.btn-keep');
            const otherDeleteBtn = otherAsset.querySelector('.btn-delete');
            otherKeepBtn.classList.remove('btn-highlighted');
            otherDeleteBtn.classList.remove('btn-highlighted');
            otherAsset.classList.remove('selected', 'to-delete');
            delete decisions[groupId][index];
        });

        // Clean up empty group decision
        if (Object.keys(decisions[groupId]).length === 0) {
            delete decisions[groupId];
        }
    }

    updateProgress();

    // Update modal button states if modal is open
    if (document.getElementById('imageModal').style.display === 'block') {
        updateModalButtonStates();
    }
}

function keepAsset(groupId, assetId) {
    if (!decisions[groupId]) {
        decisions[groupId] = {};
    }

    decisions[groupId][assetId] = 'keep';

    // Update visual state and button highlighting
    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    group.forEach((asset, index) => {
        const keepBtn = asset.querySelector('.btn-keep');
        const deleteBtn = asset.querySelector('.btn-delete');

        // Clear all highlights first
        keepBtn.classList.remove('btn-highlighted');
        deleteBtn.classList.remove('btn-highlighted');
        asset.classList.remove('selected', 'to-delete');

        if (index === assetId) {
            // This asset is kept
            asset.classList.add('selected');
            keepBtn.classList.add('btn-highlighted');
            decisions[groupId][index] = 'keep';
        } else {
            // Other assets are deleted
            asset.classList.add('to-delete');
            deleteBtn.classList.add('btn-highlighted');
            decisions[groupId][index] = 'delete';
        }
    });

    updateProgress();

    // Update modal button states if modal is open
    if (document.getElementById('imageModal').style.display === 'block') {
        updateModalButtonStates();
    }
}

function deleteAsset(groupId, assetId) {
    if (!decisions[groupId]) {
        decisions[groupId] = {};
    }

    decisions[groupId][assetId] = 'delete';

    // Update visual state and button highlighting
    const asset = document.getElementById(`asset-${groupId}-${assetId}`);
    const keepBtn = asset.querySelector('.btn-keep');
    const deleteBtn = asset.querySelector('.btn-delete');

    // Clear highlights first
    keepBtn.classList.remove('btn-highlighted');
    deleteBtn.classList.remove('btn-highlighted');
    asset.classList.remove('selected');

    // Apply delete state
    asset.classList.add('to-delete');
    deleteBtn.classList.add('btn-highlighted');

    updateProgress();

    // Update modal button states if modal is open
    if (document.getElementById('imageModal').style.display === 'block') {
        updateModalButtonStates();
    }
}

function resetGroup(groupId) {
    delete decisions[groupId];

    const group = document.querySelectorAll(`#group-${groupId} .asset`);
    group.forEach(asset => {
        const keepBtn = asset.querySelector('.btn-keep');
        const deleteBtn = asset.querySelector('.btn-delete');

        // Clear visual states and button highlights
        asset.classList.remove('selected', 'to-delete');
        keepBtn.classList.remove('btn-highlighted');
        deleteBtn.classList.remove('btn-highlighted');
    });

    updateProgress();

    // Update modal button states if modal is open
    if (document.getElementById('imageModal').style.display === 'block') {
        updateModalButtonStates();
    }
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

    // Update modal button states to reflect current decisions
    updateModalButtonStates();
}

// Update modal button highlighting based on current decisions
function updateModalButtonStates() {
    if (currentModalGroup === -1 || currentModalAsset === -1) return;

    const keepBtn = document.getElementById('modalKeepBtn');
    const deleteBtn = document.getElementById('modalDeleteBtn');
    const keepBothBtn = document.getElementById('modalKeepBothBtn');
    const deleteBothBtn = document.getElementById('modalDeleteBothBtn');

    // Clear all highlights first
    [keepBtn, deleteBtn, keepBothBtn, deleteBothBtn].forEach(btn => {
        if (btn) {
            btn.classList.remove('btn-highlighted');
        }
    });

    // Check current group decisions
    const groupDecisions = decisions[currentModalGroup] || {};
    const currentAssetDecision = groupDecisions[currentModalAsset];

    // Count decisions in group
    const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
    const totalAssets = groupAssets.length;
    const keepCount = Object.values(groupDecisions).filter(d => d === 'keep').length;
    const deleteCount = Object.values(groupDecisions).filter(d => d === 'delete').length;

    // Highlight current asset decision
    if (currentAssetDecision === 'keep' && keepBtn) {
        keepBtn.classList.add('btn-highlighted');
    } else if (currentAssetDecision === 'delete' && deleteBtn) {
        deleteBtn.classList.add('btn-highlighted');
    }

    // Highlight group decisions
    if (keepCount === totalAssets && totalAssets > 0 && keepBothBtn) {
        // All assets are kept (and there are assets)
        keepBothBtn.classList.add('btn-highlighted');
    } else if (deleteCount === totalAssets && totalAssets > 0 && deleteBothBtn) {
        // All assets are deleted (and there are assets)
        deleteBothBtn.classList.add('btn-highlighted');
    } else if (Object.keys(groupDecisions).length === 0 && totalAssets > 0 && keepBothBtn) {
        // No decisions made = Keep Both (default safe state)
        keepBothBtn.classList.add('btn-highlighted');
    }
}

// Modal button functions with toggle support
function keepAssetFromModal() {
    if (currentModalGroup !== -1 && currentModalAsset !== -1) {
        const groupDecisions = decisions[currentModalGroup] || {};
        const currentDecision = groupDecisions[currentModalAsset];

        if (currentDecision === 'keep') {
            // Toggle off - reset the group
            resetGroup(currentModalGroup);
        } else {
            // Set to keep
            keepAsset(currentModalGroup, currentModalAsset);
        }
        updateModalButtonStates();
    }
}

function deleteAssetFromModal() {
    if (currentModalGroup !== -1 && currentModalAsset !== -1) {
        const groupDecisions = decisions[currentModalGroup] || {};
        const currentDecision = groupDecisions[currentModalAsset];

        if (currentDecision === 'delete') {
            // Toggle off - reset the group
            resetGroup(currentModalGroup);
        } else {
            // Set to delete
            deleteAsset(currentModalGroup, currentModalAsset);
        }
        updateModalButtonStates();
    }
}

function keepBothFromModal() {
    if (currentModalGroup !== -1) {
        const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
        const groupDecisions = decisions[currentModalGroup] || {};
        const keepCount = Object.values(groupDecisions).filter(d => d === 'keep').length;

        if (keepCount === groupAssets.length) {
            // All are already kept - toggle off (reset)
            resetGroup(currentModalGroup);
        } else {
            // Set all to keep (no decisions = keep both)
            delete decisions[currentModalGroup];

            // Remove visual states from all assets in group
            groupAssets.forEach(asset => {
                const keepBtn = asset.querySelector('.btn-keep');
                const deleteBtn = asset.querySelector('.btn-delete');

                asset.classList.remove('selected', 'to-delete');
                keepBtn.classList.remove('btn-highlighted');
                deleteBtn.classList.remove('btn-highlighted');
            });

            updateProgress();
        }
        updateModalButtonStates();
    }
}

function deleteBothFromModal() {
    if (currentModalGroup !== -1) {
        const groupAssets = document.querySelectorAll(`#group-${currentModalGroup} .asset`);
        const groupDecisions = decisions[currentModalGroup] || {};
        const deleteCount = Object.values(groupDecisions).filter(d => d === 'delete').length;

        if (deleteCount === groupAssets.length) {
            // All are already deleted - toggle off (reset)
            resetGroup(currentModalGroup);
        } else {
            // Mark all assets in group for deletion
            if (!decisions[currentModalGroup]) {
                decisions[currentModalGroup] = {};
            }

            groupAssets.forEach((asset, index) => {
                const keepBtn = asset.querySelector('.btn-keep');
                const deleteBtn = asset.querySelector('.btn-delete');

                decisions[currentModalGroup][index] = 'delete';
                asset.classList.remove('selected');
                asset.classList.add('to-delete');
                keepBtn.classList.remove('btn-highlighted');
                deleteBtn.classList.add('btn-highlighted');
            });

            updateProgress();
        }
        updateModalButtonStates();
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
window.onclick = function (event) {
    const modal = document.getElementById('imageModal');
    if (event.target === modal) {
        closeModal();
    }
}

// Keyboard navigation
document.addEventListener('keydown', function (event) {
    const modal = document.getElementById('imageModal');
    if (modal.style.display === 'block') {
        switch (event.key) {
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
            case 'Backspace':
                if (event.shiftKey) {
                    // Shift + Backspace: Delete all assets in group
                    deleteBothFromModal();
                } else {
                    // Backspace: Delete current asset
                    deleteAssetFromModal();
                }
                event.preventDefault();
                break;
            case 'Enter':
                if (event.shiftKey) {
                    // Shift + Enter: Keep all assets in group
                    keepBothFromModal();
                } else {
                    // Enter: Keep current asset
                    keepAssetFromModal();
                }
                event.preventDefault();
                break;
        }
    }
});
