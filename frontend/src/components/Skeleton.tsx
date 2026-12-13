import type { CSSProperties } from 'react';

export default function Skeleton({
  width = '100%',
  height = 18,
  radius = 6,
  style,
  className = '',
}: {
  width?: number | string;
  height?: number | string;
  radius?: number | string;
  style?: CSSProperties;
  className?: string;
}) {
  return (
    <div
      aria-hidden="true"
      className={`ui-skeleton ${className}`.trim()}
      style={{
        width,
        height,
        borderRadius: radius,
        ...style,
      }}
    />
  );
}
