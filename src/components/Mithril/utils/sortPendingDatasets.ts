import type { PendingDataset } from "../services/datasets/types";

export function sortPendingDatasets(datasets: PendingDataset[]): PendingDataset[] {
  return [...datasets].sort((a, b) => a.partIndex - b.partIndex);
}
