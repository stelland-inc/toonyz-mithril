import type {
  VideoProvider,
  VideoSubmitRequest,
  VideoSubmitResult,
  VideoStatusResult,
  ProviderConstraints,
} from "../types";
import { SEEDANCE_CONSTRAINTS } from "./config";

export class SeedanceProvider implements VideoProvider {
  readonly id = "seedance";
  readonly name = "Seedance";
  readonly description = "ByteDance Seedance 2.0 Fast video generation model";
  readonly modelName = "dreamina-seedance-2-0-fast-260128";

  getConstraints(): ProviderConstraints {
    return SEEDANCE_CONSTRAINTS;
  }

  validateRequest(request: VideoSubmitRequest): string | null {
    if (!request.prompt || typeof request.prompt !== "string") {
      return "Prompt is required and must be a string";
    }
    if (!request.aspectRatio || !["16:9", "9:16"].includes(request.aspectRatio)) {
      return "Aspect ratio must be '16:9' or '9:16'";
    }
    return null;
  }

  mapDuration(requestedDuration: number): number {
    const validDurations = SEEDANCE_CONSTRAINTS.durations;
    return validDurations.reduce((prev, curr) =>
      Math.abs(curr - requestedDuration) < Math.abs(prev - requestedDuration)
        ? curr
        : prev
    );
  }

  async submitJob(_request: VideoSubmitRequest): Promise<VideoSubmitResult> {
    throw new Error(
      "SeedanceProvider.submitJob should not be called directly. Use the API route instead."
    );
  }

  async checkStatus(_jobId: string): Promise<VideoStatusResult> {
    throw new Error(
      "SeedanceProvider.checkStatus should not be called directly. Use the API route instead."
    );
  }
}

export const seedanceProvider = new SeedanceProvider();

export { SEEDANCE_CONSTRAINTS, getSeedanceImageDimensions } from "./config";
