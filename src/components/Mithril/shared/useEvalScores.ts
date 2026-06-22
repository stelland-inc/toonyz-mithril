'use client';

import { useState, useEffect } from 'react';
import { subscribeToEvalScores } from '../services/firestore/jobQueue';
import type { EvalScoreSchemaDoc, EvalScoreJudgeDoc } from '../services/firestore/types';

export function useEvalScores(jobId: string | null) {
  const [schemaScore, setSchemaScore] = useState<EvalScoreSchemaDoc | null>(null);
  const [judgeScore, setJudgeScore] = useState<EvalScoreJudgeDoc | null>(null);

  useEffect(() => {
    setSchemaScore(null);
    setJudgeScore(null);
  }, [jobId]);

  useEffect(() => {
    if (!jobId) return;
    const unsub = subscribeToEvalScores(jobId, (scores) => {
      for (const s of scores) {
        if (s.check === 'schema_validation') setSchemaScore(s as EvalScoreSchemaDoc);
        if (s.check === 'llm_judge') setJudgeScore(s as EvalScoreJudgeDoc);
      }
    });
    return unsub;
  }, [jobId]);

  return { schemaScore, judgeScore };
}
