import React from 'react';
import { Moon, Sun } from 'lucide-react';
import { toggleTheme, useTheme } from '../../utils/theme';

export const ThemeToggle: React.FC = () => {
  const isDark = useTheme() === 'dark';
  const label = isDark ? 'Switch to light mode' : 'Switch to dark mode';
  const Icon = isDark ? Sun : Moon;
  return (
    <button type="button" className="btn btn-ghost btn-icon" onClick={toggleTheme} aria-label={label} title={label}>
      <Icon size={17} aria-hidden="true" />
    </button>
  );
};
