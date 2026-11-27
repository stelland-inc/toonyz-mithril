import { describe, expect, it } from 'vitest';
import {
  PROJECT_DELETION_AVAILABLE,
  PROJECT_DELETION_UNAVAILABLE_MESSAGE,
  ProjectDeletionUnavailableError,
  assertProjectDeletionAvailable,
} from '../projectDeletion';

describe('project deletion (D-4)', () => {
  it('is unavailable', () => {
    expect(PROJECT_DELETION_AVAILABLE).toBe(false);
  });

  it('the guard throws a named error with the message', () => {
    expect(() => assertProjectDeletionAvailable()).toThrow(ProjectDeletionUnavailableError);
    try {
      assertProjectDeletionAvailable();
    } catch (error) {
      expect((error as Error).name).toBe('ProjectDeletionUnavailableError');
      expect((error as Error).message).toBe(PROJECT_DELETION_UNAVAILABLE_MESSAGE);
    }
  });
});
