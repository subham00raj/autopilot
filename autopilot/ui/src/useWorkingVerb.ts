import { useEffect, useState } from 'react';
import { WORKING_VERBS } from './workingVerbs';

export function useWorkingVerb(run: string | null, paused: boolean): string {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    if (run) setIndex(Math.floor(Math.random() * WORKING_VERBS.length));
  }, [run]);
  useEffect(() => {
    if (!run || paused) return;
    const timer = window.setInterval(() => {
      setIndex((current) => (current + 1) % WORKING_VERBS.length);
    }, 2400);
    return () => window.clearInterval(timer);
  }, [run, paused]);
  return WORKING_VERBS[index];
}
