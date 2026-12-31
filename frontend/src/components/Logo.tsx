/** ZELL's creature. It walks while a run is under way. */
export function Mascot({
  size = 28,
  walking = false,
}: {
  size?: number;
  walking?: boolean;
}) {
  return (
    <svg
      aria-hidden="true"
      className={walking ? "mascot walking" : "mascot"}
      width={size}
      height={size}
      viewBox="8 -4 106 106"
    >
      <g fill="none" stroke="#d8351a" strokeWidth="10.5" strokeLinecap="round">
        <path className="leg" d="M43 72C38 79 27 75 27 84L26.500 88" />
        <path className="leg" d="M62 73C60 80 53 82 57 88L62 92" />
        <path className="leg" d="M82 71C91 72 99 70 101 76L102 82" />
      </g>
      <g className="body">
        <path
          fill="#f04a12"
          d="M25 69C18 62 15 56 15 52C15 45 19 40 24.700 37.300C27 29 29 21 34 15C39 7 46 4.300 55 4.300C67 4.300 75 8 80 14C85 19 88 25 90.500 30.300C98 29.500 103 32 105 37C107.500 43 107 49 105 55C103 61 99 65 94 67.500C82 73 70 75.300 58 75.300C44 75.300 31 75 25 69Z"
        />
        <path
          fill="#e2322d"
          d="M29 67C20 60 18 54 18.500 50C19.500 44 23 41 28.500 38.500C31 28 33 21 38 16C43 9.500 50 7 58 7C68 7 75 10 80 16C84 21 86 26 89 32.500C97 31.500 102 34 104 39C106 45 105 50 103 55C101 60 97 63 92 65.500C81 70 70 71 58 71C46 71 35 71 29 67Z"
        />
        <g stroke="#a30f33" strokeWidth="1.700" strokeLinecap="round">
          <path d="M47 46L44.700 53M56 41L46 62M59.500 46L53 58M67.500 48L62 57M75 43L70.500 59M81 39L78 60" />
        </g>
        <g className="eyes">
          <ellipse
            cx="33"
            cy="52"
            rx="11"
            ry="12.300"
            transform="rotate(-20 33 52)"
            fill="#f4e4de"
          />
          <path
            d="M40 47.200A8.600 8.900 0 1 0 40.200 54.600L34.500 51Z"
            fill="#2b0120"
          />
          <ellipse
            cx="92"
            cy="45"
            rx="9.400"
            ry="12"
            transform="rotate(20 92 45)"
            fill="#f4e4de"
          />
          <path
            d="M98.400 41.300A6.800 8.800 18 1 0 98.200 48.500L94.500 45.500Z"
            fill="#2b0120"
          />
        </g>
      </g>
    </svg>
  );
}

export function Wordmark({ height = 18 }: { height?: number }) {
  return (
    <svg
      role="img"
      aria-label="ZELL"
      height={height}
      viewBox="0 0 90 28"
      className="wordmark"
    >
      <g fill="currentColor" transform="translate(6 0) skewX(-12)">
        <path d="M0 0H22V6.500L10.500 21.500H22V28H0V21.500L11.500 6.500H0Z" />
        <path d="M26 0H45V6.500H33.500V10.800H43V17H33.500V21.500H45V28H26Z" />
        <path d="M49 0H56.500V21.500H67V28H49Z" />
        <path d="M71 0H78.500V21.500H89V28H71Z" />
      </g>
    </svg>
  );
}
