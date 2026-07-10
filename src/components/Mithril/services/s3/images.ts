/**
 * S3 Image Service for Mithril
 * Client-side service for uploading/deleting images to S3 via API routes
 *
 * S3 Key Structure:
 * mithril/{projectId}/
 * ├── characters/{characterId}.webp
 * ├── backgrounds/{bgId}/{angle}.webp
 * ├── storyboard/{sceneIndex}_{clipIndex}.webp
 * └── videos/{clipId}.mp4
 */

import {
  UploadImageRequest,
  UploadImageResponse,
  DeleteImageRequest,
  DeleteImageResponse,
  UploadVideoRequest,
  UploadVideoResponse,
  DeleteVideoRequest,
  DeleteVideoResponse,
  ClearProjectRequest,
  ClearProjectResponse,
  CopyProjectFilesRequest,
  CopyProjectFilesResponse,
  CharacterImageSubtype,
  ImageGenImageSubtype,
  I2VImageSubtype,
  getCharacterImageKey,
  getBackgroundImageKey,
  getStoryboardImageKey,
  getVideoKey,
  getCharacterProfileImageKey,
  getCharacterMasterSheetKey,
  getCharacterModeImageKey,
  getStyleSlotImageKey,
  getImageGenFrameKey,
  getImageGenRemixKey,
  getImageGenEditedKey,
  getImageGenInpaintKey,
  getI2VPageKey,
  getI2VPanelKey,
  getI2VPanelEditorKey,
  getI2VPanelColorizerKey,
  getI2VPanelColorizerRefKey,
} from './types';

const IMAGE_API_URL = '/api/mithril/s3/image';
const VIDEO_API_URL = '/api/mithril/s3/video';
const TEXT_API_URL = '/api/mithril/s3/text';
const CLEAR_PROJECT_API_URL = '/api/mithril/s3/clear-project';
const COPY_PROJECT_API_URL = '/api/mithril/s3/copy-project';

// ============================================================================
// Character Images
// ============================================================================

/**
 * Upload a character image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadCharacterImage(
  projectId: string,
  characterId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload character image');
  }

  return result.url;
}

/**
 * Delete a character image from S3
 */
export async function deleteCharacterImage(
  projectId: string,
  characterId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete character image');
  }
}

// ============================================================================
// Background Images
// ============================================================================

/**
 * Upload a background image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadBackgroundImage(
  projectId: string,
  bgId: string,
  angle: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'background',
    bgId,
    angle,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload background image');
  }

  return result.url;
}

/**
 * Delete a specific background angle image from S3
 */
export async function deleteBackgroundImage(
  projectId: string,
  bgId: string,
  angle: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'background',
    bgId,
    angle,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete background image');
  }
}

/**
 * Delete all angle images for a background from S3
 */
export async function deleteAllBackgroundImages(
  projectId: string,
  bgId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'background',
    bgId,
    // No angle = delete all
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete background images');
  }
}

/**
 * Upload a background reference image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadBackgroundReferenceImage(
  projectId: string,
  bgId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'background',
    bgId,
    angle: '_reference', // Special angle name for reference image
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload background reference image');
  }

  return result.url;
}

/**
 * Delete a background reference image from S3
 */
export async function deleteBackgroundReferenceImage(
  projectId: string,
  bgId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'background',
    bgId,
    angle: '_reference', // Special angle name for reference image
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete background reference image');
  }
}

// ============================================================================
// Storyboard Images
// ============================================================================

/**
 * Upload a storyboard clip image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadStoryboardImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'storyboard',
    sceneIndex,
    clipIndex,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload storyboard image');
  }

  return result.url;
}

/**
 * Delete a storyboard clip image from S3
 */
export async function deleteStoryboardImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'storyboard',
    sceneIndex,
    clipIndex,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete storyboard image');
  }
}

// ============================================================================
// Videos
// ============================================================================

/**
 * Download video from URL and upload to S3
 * @returns S3 URL for the uploaded video
 */
export async function uploadVideo(
  projectId: string,
  clipId: string,
  videoUrl: string
): Promise<string> {
  const request: UploadVideoRequest = {
    projectId,
    clipId,
    videoUrl,
  };

  const response = await fetch(VIDEO_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadVideoResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload video');
  }

  return result.url;
}

/**
 * Delete a video from S3
 */
export async function deleteVideo(
  projectId: string,
  clipId: string
): Promise<void> {
  const request: DeleteVideoRequest = {
    projectId,
    clipId,
  };

  const response = await fetch(VIDEO_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteVideoResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete video');
  }
}

// ============================================================================
// Project Cleanup
// ============================================================================

/**
 * Clear all S3 files for a project (images and videos)
 * Used when deleting a project
 */
export async function clearAllProjectFiles(projectId: string): Promise<number> {
  const request: ClearProjectRequest = {
    projectId,
  };

  const response = await fetch(CLEAR_PROJECT_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: ClearProjectResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to clear project files');
  }

  return result.deletedCount;
}

/**
 * Copy all S3 files from one project to another across image/video buckets.
 * Used by project duplication to keep generated assets independent.
 */
export async function copyAllProjectFiles(
  sourceProjectId: string,
  destinationProjectId: string
): Promise<number> {
  const request: CopyProjectFilesRequest = {
    sourceProjectId,
    destinationProjectId,
  };

  const response = await fetch(COPY_PROJECT_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: CopyProjectFilesResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to copy project files');
  }

  return result.copiedCount;
}

// ============================================================================
// Character Sheet v2 - Profile, Master Sheet, Mode Images
// ============================================================================

/**
 * Upload a character profile image (1:1 headshot) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadCharacterProfileImage(
  projectId: string,
  characterId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'profile',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload character profile image');
  }

  return result.url;
}

/**
 * Delete a character profile image from S3
 */
export async function deleteCharacterProfileImage(
  projectId: string,
  characterId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'profile',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete character profile image');
  }
}

/**
 * Upload a character master sheet image (16:9, 4 views) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadCharacterMasterSheetImage(
  projectId: string,
  characterId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'mastersheet',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload character master sheet image');
  }

  return result.url;
}

/**
 * Delete a character master sheet image from S3
 */
export async function deleteCharacterMasterSheetImage(
  projectId: string,
  characterId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'mastersheet',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete character master sheet image');
  }
}

/**
 * Upload a character animation sheet image (16:9, mouth/motion/lighting) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadCharacterAnimationSheetImage(
  projectId: string,
  characterId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'animationsheet',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload character animation sheet image');
  }

  return result.url;
}

/**
 * Delete a character animation sheet image from S3
 */
export async function deleteCharacterAnimationSheetImage(
  projectId: string,
  characterId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'animationsheet',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete character animation sheet image');
  }
}

/**
 * Upload a character mode image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadCharacterModeImage(
  projectId: string,
  characterId: string,
  modeId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'mode',
    modeId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload character mode image');
  }

  return result.url;
}

/**
 * Delete a character mode image from S3
 */
export async function deleteCharacterModeImage(
  projectId: string,
  characterId: string,
  modeId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'character',
    characterId,
    characterSubtype: 'mode',
    modeId,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete character mode image');
  }
}

// ============================================================================
// Style Slot Images
// ============================================================================

/**
 * Upload a style slot image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadStyleSlotImage(
  projectId: string,
  slotIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'style-slot',
    slotIndex,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload style slot image');
  }

  return result.url;
}

/**
 * Delete a style slot image from S3
 */
export async function deleteStyleSlotImage(
  projectId: string,
  slotIndex: number
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'style-slot',
    slotIndex,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete style slot image');
  }
}

// ============================================================================
// Prop Designer Images (Stage 5)
// ============================================================================

/**
 * Upload a prop design sheet image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadPropDesignSheetImage(
  projectId: string,
  propId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'prop',
    propId,
    propSubtype: 'designsheet',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload prop design sheet image');
  }

  return result.url;
}

/**
 * Upload a prop reference image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadPropReferenceImage(
  projectId: string,
  propId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'prop',
    propId,
    propSubtype: 'reference',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload prop reference image');
  }

  return result.url;
}

/**
 * Delete a prop design sheet image from S3
 */
export async function deletePropDesignSheetImage(
  projectId: string,
  propId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'prop',
    propId,
    propSubtype: 'designsheet',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete prop design sheet image');
  }
}

/**
 * Delete a prop reference image from S3
 */
export async function deletePropReferenceImage(
  projectId: string,
  propId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'prop',
    propId,
    propSubtype: 'reference',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete prop reference image');
  }
}

/**
 * Delete all images for a prop (both design sheet and reference)
 */
export async function deletePropImages(
  projectId: string,
  propId: string
): Promise<void> {
  // Delete design sheet
  try {
    await deletePropDesignSheetImage(projectId, propId);
  } catch (error) {
    console.warn(`Failed to delete prop design sheet for ${propId}:`, error);
  }

  // Delete reference image
  try {
    await deletePropReferenceImage(projectId, propId);
  } catch (error) {
    console.warn(`Failed to delete prop reference for ${propId}:`, error);
  }
}

// ============================================================================
// ImageGen Images (Stage 6)
// ============================================================================

/**
 * Upload an imagegen frame image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadImageGenFrameImage(
  projectId: string,
  frameId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'frame',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload imagegen frame image');
  }

  return result.url;
}

/**
 * Upload an imagegen remix image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadImageGenRemixImage(
  projectId: string,
  frameId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'remix',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload imagegen remix image');
  }

  return result.url;
}

/**
 * Upload an imagegen inpaint result image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadImageGenInpaintImage(
  projectId: string,
  frameId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'inpaint',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload imagegen inpaint image');
  }

  return result.url;
}

/**
 * Upload an imagegen edited image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadImageGenEditedImage(
  projectId: string,
  frameId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'edited',
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload imagegen edited image');
  }

  return result.url;
}

/**
 * Delete an imagegen frame image from S3
 */
export async function deleteImageGenFrameImage(
  projectId: string,
  frameId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'frame',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete imagegen frame image');
  }
}

/**
 * Delete an imagegen remix image from S3
 */
export async function deleteImageGenRemixImage(
  projectId: string,
  frameId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'remix',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete imagegen remix image');
  }
}

/**
 * Delete an imagegen edited image from S3
 */
export async function deleteImageGenEditedImage(
  projectId: string,
  frameId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId,
    imageGenSubtype: 'edited',
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete imagegen edited image');
  }
}

// ============================================================================
// ImageGen Replacement Assets
// ============================================================================

/**
 * Upload a replacement asset (character or background) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadImageGenReplacementAsset(
  projectId: string,
  assetId: string,
  category: 'character' | 'background',
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId: `replacement_${category}_${assetId}`,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload replacement asset');
  }

  return result.url;
}

/**
 * Delete a replacement asset from S3
 */
export async function deleteImageGenReplacementAsset(
  projectId: string,
  assetId: string,
  category: 'character' | 'background'
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'imagegen',
    frameId: `replacement_${category}_${assetId}`,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete replacement asset');
  }
}

// ============================================================================
// Image-to-Video (I2V) Images
// ============================================================================

/**
 * Upload an I2V page image (full manga page) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VPageImage(
  projectId: string,
  pageIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const key = getI2VPageKey(projectId, pageIndex);

  // Request a presigned PUT URL — avoids routing base64 through Next.js body parser
  // which has a 4 MB limit (problematic for tall webtoon pages).
  const presignRes = await fetch('/api/mithril/s3/presign', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key, contentType: mimeType }),
  });

  const presignData = await presignRes.json();
  if (!presignRes.ok) {
    throw new Error(presignData.error || 'Failed to get presigned upload URL');
  }

  // Convert base64 → binary and PUT directly to S3 (bypasses Next.js entirely)
  const binaryStr = atob(base64);
  const bytes = Uint8Array.from(binaryStr, (c) => c.charCodeAt(0));

  const uploadRes = await fetch(presignData.presignedUrl, {
    method: 'PUT',
    headers: { 'Content-Type': mimeType },
    body: bytes,
  });

  if (!uploadRes.ok) {
    throw new Error('Failed to upload I2V page image to S3');
  }

  return presignData.fileUrl;
}

/**
 * Upload an I2V panel image (cropped panel) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VPanelImage(
  projectId: string,
  pageIndex: number,
  panelIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel',
    pageIndex,
    panelIndex,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload I2V panel image');
  }

  return result.url;
}

/**
 * Delete an I2V page image from S3
 */
export async function deleteI2VPageImage(
  projectId: string,
  pageIndex: number
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'page',
    pageIndex,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete I2V page image');
  }
}

/**
 * Delete an I2V panel image from S3
 */
export async function deleteI2VPanelImage(
  projectId: string,
  pageIndex: number,
  panelIndex: number
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel',
    pageIndex,
    panelIndex,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete I2V panel image');
  }
}

/**
 * Delete all I2V images (pages and panels) for a project from S3
 */
export async function clearAllI2VImages(projectId: string): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    // No pageIndex = delete all
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to clear I2V images');
  }
}

// ============================================================================
// I2V Panel Editor Original Images
// ============================================================================

/**
 * Upload a panel editor original image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VPanelEditorImage(
  projectId: string,
  panelEditorId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel-editor',
    panelEditorId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload panel editor image');
  }

  return result.url;
}

/**
 * Overwrite an existing S3 object in-place using its known key.
 * Used to replace a generation result with a remix result at the same URL,
 * so Firestore references stay valid without needing an update.
 *
 * @param projectId  - Project ID (used for ownership validation server-side)
 * @param s3Key      - Full S3 key derived from the existing result URL's pathname
 * @param base64     - New image data (base64, no data-URI prefix)
 * @param mimeType   - MIME type of the new image
 * @returns The same CloudFront URL as before (key unchanged)
 */
export async function overwriteS3Image(
  projectId: string,
  s3Key: string,
  base64: string,
  mimeType = 'image/jpeg'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'raw',
    rawKey: s3Key,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to overwrite S3 image');
  }

  return result.url;
}

/**
 * Upload a panel colorizer original image to S3
 */
export async function uploadI2VPanelColorizerImage(
  projectId: string,
  panelColorizerId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel-colorizer',
    panelColorizerId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to upload panel colorizer image');
  return result.url;
}

/**
 * Upload a panel colorizer reference image (character sheet) to S3
 */
export async function uploadI2VPanelColorizerRefImage(
  projectId: string,
  panelColorizerId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel-colorizer-ref',
    panelColorizerId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to upload panel colorizer reference image');
  return result.url;
}

/**
 * Delete a panel colorizer original image from S3
 */
export async function deleteI2VPanelColorizerImage(
  projectId: string,
  panelColorizerId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel-colorizer',
    panelColorizerId,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to delete panel colorizer image');
}

/**
 * Upload a tight-cropped character reference image for the roster to S3
 */
export async function uploadI2VCharacterRefImage(
  projectId: string,
  characterId: string,
  base64: string,
  mimeType = 'image/jpeg'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'character-ref',
    panelColorizerId: characterId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to upload character ref image');
  return result.url;
}

/**
 * Upload a generated character sheet image (turnaround) for the roster to S3
 */
export async function uploadI2VCharacterSheetImage(
  projectId: string,
  characterId: string,
  base64: string,
  mimeType = 'image/jpeg'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'character-sheet',
    panelColorizerId: characterId,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to upload character sheet image');
  return result.url;
}

/**
 * Delete a generated character sheet image from S3
 */
export async function deleteI2VCharacterSheetImage(
  projectId: string,
  characterId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'character-sheet',
    panelColorizerId: characterId,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to delete character sheet image');
}

/**
 * Delete a panel colorizer reference image from S3
 */
export async function deleteI2VPanelColorizerRefImage(
  projectId: string,
  panelColorizerId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel-colorizer-ref',
    panelColorizerId,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to delete panel colorizer reference image');
}

/**
 * Delete a panel editor original image from S3
 */
export async function deleteI2VPanelEditorImage(
  projectId: string,
  panelEditorId: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'panel-editor',
    panelEditorId,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete panel editor image');
  }
}

/**
 * Delete a project-scoped S3 object by its raw key.
 */
export async function deleteRawS3Image(
  projectId: string,
  rawKey: string
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'raw',
    rawKey,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete raw S3 image');
  }
}

// ============================================================================
// URL Generators (for reference, primarily used server-side)
// ============================================================================

// ============================================================================
// I2V Storyboard Images (Stage 4)
// ============================================================================

/**
 * Upload an I2V storyboard frame image (start frame) to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VStoryboardFrameImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-frame',
    i2vSceneIndex: sceneIndex,
    i2vClipIndex: clipIndex,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload I2V storyboard frame image');
  }

  return result.url;
}

/**
 * Upload an I2V storyboard frame end image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VStoryboardFrameEndImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-frame-end',
    i2vSceneIndex: sceneIndex,
    i2vClipIndex: clipIndex,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload I2V storyboard frame end image');
  }

  return result.url;
}

/**
 * Upload an I2V storyboard asset image to S3
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VStoryboardAssetImage(
  projectId: string,
  assetId: string,
  assetType: 'character' | 'background',
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-asset',
    assetId,
    assetType,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload I2V storyboard asset image');
  }

  return result.url;
}

/**
 * Upload an I2V storyboard reference image to S3 (custom user-uploaded reference per clip)
 * @returns S3 URL for the uploaded image
 */
export async function uploadI2VStoryboardReferenceImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const request: UploadImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-reference',
    i2vSceneIndex: sceneIndex,
    i2vClipIndex: clipIndex,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to upload I2V storyboard reference image');
  }

  return result.url;
}

/**
 * Delete an I2V storyboard frame image from S3
 */
export async function deleteI2VStoryboardFrameImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-frame',
    i2vSceneIndex: sceneIndex,
    i2vClipIndex: clipIndex,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete I2V storyboard frame image');
  }
}

/**
 * Delete an I2V storyboard frame end image from S3
 */
export async function deleteI2VStoryboardFrameEndImage(
  projectId: string,
  sceneIndex: number,
  clipIndex: number
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-frame-end',
    i2vSceneIndex: sceneIndex,
    i2vClipIndex: clipIndex,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete I2V storyboard frame end image');
  }
}

/**
 * Delete an I2V storyboard asset image from S3
 */
export async function deleteI2VStoryboardAssetImage(
  projectId: string,
  assetId: string,
  assetType: 'character' | 'background'
): Promise<void> {
  const request: DeleteImageRequest = {
    projectId,
    imageType: 'i2v',
    i2vSubtype: 'storyboard-asset',
    assetId,
    assetType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: DeleteImageResponse = await response.json();

  if (!result.success) {
    throw new Error(result.error || 'Failed to delete I2V storyboard asset image');
  }
}

export {
  getCharacterImageKey,
  getBackgroundImageKey,
  getStoryboardImageKey,
  getVideoKey,
  getCharacterProfileImageKey,
  getCharacterMasterSheetKey,
  getCharacterModeImageKey,
  getStyleSlotImageKey,
  getImageGenFrameKey,
  getImageGenRemixKey,
  getImageGenEditedKey,
  getI2VPageKey,
  getI2VPanelKey,
  getI2VPanelEditorKey,
  getI2VPanelColorizerKey,
  getI2VPanelColorizerRefKey,
};

// ============================================================================
// Thumbnail
// ============================================================================

/**
 * Upload a thumbnail image to S3 using a timestamped raw key.
 * @returns S3 URL for the uploaded thumbnail
 */
export async function uploadThumbnailImage(
  projectId: string,
  base64: string,
  mimeType = 'image/webp'
): Promise<string> {
  const timestamp = Date.now();
  const ext = mimeType === 'image/png' ? 'png' : mimeType === 'image/jpeg' ? 'jpg' : 'webp';
  const request: UploadImageRequest = {
    projectId,
    imageType: 'raw',
    rawKey: `mithril/${projectId}/thumbnail/${timestamp}.${ext}`,
    base64,
    mimeType,
  };

  const response = await fetch(IMAGE_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  });

  const result: UploadImageResponse = await response.json();
  if (!result.success) throw new Error(result.error || 'Failed to upload thumbnail');
  return result.url;
}

// ============================================================================
// Key → URL Resolution
// ============================================================================

const PICTURES_CDN_HOST = process.env.NEXT_PUBLIC_PICTURES_S3 || '';

/**
 * Resolve a stored image reference to a loadable http(s) URL.
 * - Already-absolute http(s) URLs are returned untouched.
 * - Raw S3 keys (e.g. "mithril/{projectId}/...") are prefixed with the
 *   public CloudFront/S3 host (NEXT_PUBLIC_PICTURES_S3), matching the
 *   `https://${PICTURES_S3}/${key}` convention used across the app.
 */
export function resolveS3Url(ref: string): string {
  if (!ref) return ref;
  if (ref.startsWith('http://') || ref.startsWith('https://')) return ref;
  const key = ref.startsWith('/') ? ref.slice(1) : ref;
  if (!PICTURES_CDN_HOST) return ref;
  return `https://${PICTURES_CDN_HOST}/${key}`;
}

// ============================================================================
// Webtoon Composer Slices
// ============================================================================

/**
 * S3 key for a composed webtoon slice.
 *   mithril/{projectId}/webtoon/slices/slice_{index}.{ext}
 */
export function getWebtoonSliceKey(
  projectId: string,
  sliceIndex: number,
  ext: 'png' | 'webp' = 'png'
): string {
  return `mithril/${projectId}/webtoon/slices/slice_${sliceIndex}.${ext}`;
}

/**
 * Upload a composed webtoon slice to S3.
 *
 * Webtoon slices can be very tall/large (up to several MB each), so this uses
 * the presigned PUT route to bypass the ~4 MB Next.js body limit — mirroring
 * the uploadI2VPageImage pattern.
 *
 * @returns S3/CloudFront URL for the uploaded slice
 */
export async function uploadWebtoonSliceImage(
  projectId: string,
  sliceIndex: number,
  blob: Blob,
  mimeType: 'image/png' | 'image/webp' = 'image/png'
): Promise<{ url: string; key: string }> {
  const ext = mimeType === 'image/webp' ? 'webp' : 'png';
  const key = getWebtoonSliceKey(projectId, sliceIndex, ext);

  const presignRes = await fetch('/api/mithril/s3/presign', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key, contentType: mimeType }),
  });

  const presignData = await presignRes.json();
  if (!presignRes.ok) {
    throw new Error(presignData.error || 'Failed to get presigned upload URL');
  }

  const uploadRes = await fetch(presignData.presignedUrl, {
    method: 'PUT',
    headers: { 'Content-Type': mimeType },
    body: blob,
  });

  if (!uploadRes.ok) {
    throw new Error('Failed to upload webtoon slice to S3');
  }

  return { url: presignData.fileUrl as string, key };
}

/**
 * S3 key for a composer preview page (preview cache, not the final export).
 *   mithril/{projectId}/webtoon/preview-cache/page_{index}.png
 */
export function getWebtoonPreviewPageKey(projectId: string, pageIndex: number): string {
  return `mithril/${projectId}/webtoon/preview-cache/page_${pageIndex}.png`;
}

/**
 * Upload a composer preview page to S3 (preview cache path, distinct from slices).
 * Uses the presigned PUT route — mirrors uploadWebtoonSliceImage.
 */
export async function uploadWebtoonPreviewPageImage(
  projectId: string,
  pageIndex: number,
  blob: Blob,
): Promise<{ url: string; key: string }> {
  const key = getWebtoonPreviewPageKey(projectId, pageIndex);

  const presignRes = await fetch('/api/mithril/s3/presign', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key, contentType: 'image/png' }),
  });

  const presignData = await presignRes.json();
  if (!presignRes.ok) {
    throw new Error(presignData.error || 'Failed to get presigned upload URL for preview page');
  }

  const uploadRes = await fetch(presignData.presignedUrl, {
    method: 'PUT',
    headers: { 'Content-Type': 'image/png' },
    body: blob,
  });

  if (!uploadRes.ok) {
    throw new Error('Failed to upload webtoon preview page to S3');
  }

  return { url: presignData.fileUrl as string, key };
}

/**
 * Delete a composer preview page from S3 (preview cache path).
 * Used to clean up pages orphaned when a later save produces fewer pages.
 */
export async function deleteWebtoonPreviewPageImage(
  projectId: string,
  pageIndex: number,
): Promise<void> {
  const key = getWebtoonPreviewPageKey(projectId, pageIndex);

  const res = await fetch('/api/mithril/s3/presign', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key }),
  });

  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || 'Failed to delete webtoon preview page from S3');
  }
}

/**
 * S3 key for a manually re-framed (resized) webtoon reframe panel.
 *   mithril/{projectId}/webtoon/reframe-framed/page_{p}/panel_{i}_w{wPct}h{hPct}.png
 *
 * The width/height percentages are baked into the key so each distinct size maps
 * to its own immutable object — switching back to a previously used size reuses
 * the existing (identical) object, and a new size yields a fresh URL so
 * CloudFront never serves a stale edge copy.
 */
export function getWebtoonReframeFramedKey(
  projectId: string,
  pageIndex: number,
  panelIndex: number,
  widthPct: number,
  heightPct: number
): string {
  const w = Math.max(0, Math.min(100, Math.round(widthPct)));
  const h = Math.max(0, Math.min(100, Math.round(heightPct)));
  return `mithril/${projectId}/webtoon/reframe-framed/page_${pageIndex}/panel_${panelIndex}_w${w}h${h}.png`;
}

/**
 * Upload a manually re-framed webtoon panel (resized, white-padded) to S3.
 *
 * Uses the presigned PUT route to bypass the ~4 MB Next.js body limit, since a
 * portrait panel PNG can be several MB — mirrors uploadWebtoonSliceImage.
 *
 * @returns S3/CloudFront URL + key for the uploaded image
 */
export async function uploadWebtoonReframeFramedImage(
  projectId: string,
  pageIndex: number,
  panelIndex: number,
  widthPct: number,
  heightPct: number,
  blob: Blob
): Promise<{ url: string; key: string }> {
  const key = getWebtoonReframeFramedKey(projectId, pageIndex, panelIndex, widthPct, heightPct);

  const presignRes = await fetch('/api/mithril/s3/presign', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key, contentType: 'image/png' }),
  });

  const presignData = await presignRes.json();
  if (!presignRes.ok) {
    throw new Error(presignData.error || 'Failed to get presigned upload URL');
  }

  const uploadRes = await fetch(presignData.presignedUrl, {
    method: 'PUT',
    headers: { 'Content-Type': 'image/png' },
    body: blob,
  });

  if (!uploadRes.ok) {
    throw new Error('Failed to upload re-framed webtoon panel to S3');
  }

  return { url: presignData.fileUrl as string, key };
}

// ============================================================================
// Dataset Upload
// ============================================================================

export async function uploadDataset(
  projectId: string,
  type: "d1" | "d2",
  partIndex: number,
  data: object,
): Promise<string> {
  const response = await fetch(TEXT_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      projectId,
      text: JSON.stringify(data, null, 2),
      textType: `dataset-${type}`,
      partIndex,
    }),
  });

  const result = await response.json();
  if (!result.success) throw new Error(result.error || `Failed to upload ${type} dataset`);
  return result.url;
}
