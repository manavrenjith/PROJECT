export function buildPracticeSearchParams(args: {
  subjectId?: string | null;
  moduleLabel?: string | null;
  topicLabel?: string | null;
  conceptId?: string | null;
  conceptTargetedEnabled: boolean;
}): string {
  const params = new URLSearchParams();
  if (args.subjectId) params.set('subjectId', args.subjectId);
  if (args.moduleLabel) {
    params.set('mode', 'MODULE_PRACTICE');
    params.set('module', args.moduleLabel);
  } else {
    params.set('mode', 'SUBJECT_PRACTICE');
  }
  if (args.topicLabel) params.set('topic', args.topicLabel);
  if (args.conceptTargetedEnabled && args.conceptId) {
    params.set('conceptId', args.conceptId);
  }
  return params.toString();
}
