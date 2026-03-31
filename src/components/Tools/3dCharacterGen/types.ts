export type CharacterJobPipelineStage = "generation" | "rigging";

export type CharacterJobStatus =
  | "pending"
  | "preparing"
  | "generating"
  | "polling"
  | "quality_gate"   // paused — awaiting user approval
  | "rigging"
  | "uploading"
  | "completed"
  | "failed"
  | "cancelled";

export interface Character3dJob {
  id: string;
  status: CharacterJobStatus;
  pipelineStage: CharacterJobPipelineStage;
  progress: number;
  sourceImageUrl: string | null;
  meshGlbUrl: string | null;     // available during quality_gate
  riggedGlbUrl: string | null;   // available after rigging completes
  finalGlbUrl: string | null;    // CloudFront CDN URL
  animationIds: string[];
  errorMessage: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface SubmitGenerationRequest {
  sourceImageUrl: string;
  sessionId: string;
}

export interface SubmitGenerationResponse {
  jobId: string;
  status: CharacterJobStatus;
}

export interface ApproveRigRequest {
  jobId: string;
  sessionId: string;
}

export interface ApproveRigResponse {
  jobId: string;
  status: CharacterJobStatus;
}

export interface JobStatusResponse {
  jobId: string;
  status: CharacterJobStatus;
  pipelineStage: CharacterJobPipelineStage;
  progress: number;
  meshGlbUrl: string | null;
  finalGlbUrl: string | null;
  animationIds: string[];
  errorMessage: string | null;
}
