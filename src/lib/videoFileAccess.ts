import { collection, getDocs, query, where } from "firebase/firestore";
import { db } from "@/lib/firestore";

/**
 * R-1 (security): which of these root-level video files (`sora_…mp4` in the videos bucket) a project's own jobs made.
 *
 * Those keys carry no project. The record of who owns one is the video job that produced it: `job_queue/{id}` holds
 * `project_id` and, once completed, `s3_file_name` (the key the worker uploaded; the server makes the name from a
 * timestamp and the provider's job ID). Only the backend writes `job_queue`: the Sandbox Firestore rules refuse every
 * client write to it. The backend copies `project_id` from the submit request without an ownership check, so a forged
 * project can only label a new file, never claim an existing one. How strong this check is depends on those rules, as
 * `canWriteProject` does (`src/lib/projectAccess.ts`).
 *
 * A name with no job, or with another project's job, is not the project's.
 */
const IN_LIMIT = 30; // Firestore's limit for an `in` filter

export async function videoFilesOfProject(projectId: string, fileNames: string[]): Promise<Set<string>> {
  const wanted = [...new Set(fileNames)];
  const owned = new Set<string>();
  for (let i = 0; i < wanted.length; i += IN_LIMIT) {
    const chunk = wanted.slice(i, i + IN_LIMIT);
    // One field only, so no composite index is needed; the project is checked on each job below.
    const snapshot = await getDocs(query(collection(db, "job_queue"), where("s3_file_name", "in", chunk)));
    for (const job of snapshot.docs) {
      const data = job.data();
      if (data.project_id === projectId && typeof data.s3_file_name === "string" && chunk.includes(data.s3_file_name)) {
        owned.add(data.s3_file_name);
      }
    }
  }
  return owned;
}
