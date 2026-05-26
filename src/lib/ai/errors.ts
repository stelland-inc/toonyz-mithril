export class AIOutputError extends Error {
  constructor(
    public readonly stage: string,
    public readonly reason: string,
    public readonly rawOutput: string,
    public readonly fieldErrors?: Record<string, string[]>
  ) {
    super(`[${stage}] ${reason}`);
    this.name = 'AIOutputError';
  }
}
