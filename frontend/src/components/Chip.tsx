import type { HTMLAttributes, ReactNode } from 'react';

export default function Chip({
  children,
  className = '',
  ...rest
}: {
  children: ReactNode;
  className?: string;
} & HTMLAttributes<HTMLSpanElement>) {
  return (
    <span className={`ui-chip ${className}`.trim()} {...rest}>
      {children}
    </span>
  );
}
