import type { ReactNode } from 'react';

export default function Page({
  wide = false,
  narrow = false,
  children,
  className = '',
}: {
  wide?: boolean;
  narrow?: boolean;
  children: ReactNode;
  className?: string;
}) {
  const sizeClass = wide ? 'is-wide' : narrow ? 'is-narrow' : '';
  return <div className={`ui-page ${sizeClass} ${className}`.trim()}>{children}</div>;
}
