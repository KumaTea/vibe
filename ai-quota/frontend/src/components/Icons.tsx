import type { SVGProps } from 'react';
import chatgptLogo from '../assets/logos/chatgpt.svg';
import geminiLogo from '../assets/logos/gemini.svg';
import claudeLogo from '../assets/logos/claude.svg';
import workbuddyLogo from '../assets/logos/workbuddy.svg';

interface LogoProps {
  className?: string;
}

export function ChatGPTIcon({ className }: LogoProps) {
  return (
    <img
      src={chatgptLogo}
      alt=""
      aria-hidden="true"
      className={`brand-logo brand-logo-chatgpt ${className ?? ''}`.trim()}
    />
  );
}

export function GeminiIcon({ className }: LogoProps) {
  return (
    <img
      src={geminiLogo}
      alt=""
      aria-hidden="true"
      className={`brand-logo brand-logo-gemini ${className ?? ''}`.trim()}
    />
  );
}

export function ClaudeIcon({ className }: LogoProps) {
  return (
    <img
      src={claudeLogo}
      alt=""
      aria-hidden="true"
      className={`brand-logo brand-logo-claude ${className ?? ''}`.trim()}
    />
  );
}

export function WorkBuddyIcon({ className }: LogoProps) {
  return (
    <img
      src={workbuddyLogo}
      alt=""
      aria-hidden="true"
      className={`brand-logo brand-logo-workbuddy ${className ?? ''}`.trim()}
    />
  );
}

export function SunIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true" {...props}>
      <circle cx="10" cy="10" r="3.5" stroke="currentColor" strokeWidth="1.6" />
      <path
        d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M15.3 4.7l-1.4 1.4M6.1 13.9l-1.4 1.4"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function MoonIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true" {...props}>
      <path
        d="M16.2 12.6A6.8 6.8 0 0 1 7.4 3.8a6.9 6.9 0 1 0 8.8 8.8Z"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function SystemThemeIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true" {...props}>
      <rect x="2.8" y="3.8" width="14.4" height="9.8" rx="2" stroke="currentColor" strokeWidth="1.6" />
      <path d="M7.2 16.5h5.6M10 13.6v2.9" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

export function BanShieldIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true" {...props}>
      <circle cx="10" cy="10" r="7.2" stroke="currentColor" strokeWidth="1.6" />
      <path d="M5.2 14.8 14.8 5.2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}
