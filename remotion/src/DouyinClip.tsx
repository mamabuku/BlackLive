import React from "react";
import {
  AbsoluteFill,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export interface CaptionToken {
  text: string;
  highlight: boolean;
  startFrame: number;
  endFrame: number;
}

export interface CaptionPhrase {
  text: string;
  startFrame: number;
  endFrame: number;
  tokens: CaptionToken[];
}

export type VariantStyle = "gold" | "platinum" | "amber";

export interface DouyinClipProps {
  videoFile: string;
  fps: number;
  durationInFrames: number;
  hookText: string;
  badgeText: string;
  ctaText: string;
  captions: CaptionPhrase[];
  variantStyle?: VariantStyle;
  camPhaseOffset?: number;
  mirrorHorizontal?: boolean;
}

const VARIANT_PALETTES: Record<
  VariantStyle,
  { accent: string; accentGrad: string; cardBg: string; badgeText: string }
> = {
  gold: {
    accent: "#F5C754",
    accentGrad: "linear-gradient(90deg, #F5C754, #FFE89E)",
    cardBg: "rgba(16, 16, 22, 0.78)",
    badgeText: "#18181C",
  },
  platinum: {
    accent: "#E2E8F0",
    accentGrad: "linear-gradient(90deg, #E2E8F0, #93C5FD)",
    cardBg: "rgba(15, 23, 42, 0.80)",
    badgeText: "#0F172A",
  },
  amber: {
    accent: "#FB923C",
    accentGrad: "linear-gradient(90deg, #FB923C, #FDE047)",
    cardBg: "rgba(28, 18, 14, 0.80)",
    badgeText: "#1C1917",
  },
};

const FONT_STACK =
  '"PingFang SC", "Hiragino Sans GB", "Heiti SC", "Microsoft YaHei", sans-serif';

export const DouyinClip: React.FC<DouyinClipProps> = ({
  videoFile,
  hookText,
  badgeText,
  ctaText,
  captions,
  variantStyle = "gold",
  camPhaseOffset = 0,
  mirrorHorizontal = false,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const palette = VARIANT_PALETTES[variantStyle] || VARIANT_PALETTES.gold;

  // Subtle camera push-in oscillation with per-variant phase offset for dedup
  const cycle = ((frame + Math.round(camPhaseOffset * fps)) % (fps * 8)) / (fps * 8);
  const camScale = 1 + 0.045 * Math.sin(cycle * Math.PI);

  // Top progress bar
  const progressPct = Math.min(100, Math.max(0, (frame / durationInFrames) * 100));

  // 3.5s Hook card animation (0 -> 3.5s)
  const hookEnd = Math.round(3.5 * fps);
  const hookVisible = frame < hookEnd;
  const hookSpring = spring({ frame, fps, config: { damping: 14, stiffness: 160 } });
  const hookFadeOut = interpolate(frame, [hookEnd - 10, hookEnd], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const hookOpacity = Math.min(hookSpring, hookFadeOut);
  const hookTranslateY = interpolate(hookSpring, [0, 1], [36, 0]);

  // Persistent top-left badge (after 3.5s)
  const badgeOpacity = interpolate(frame, [hookEnd - 4, hookEnd + 8], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const dotPulse = 0.65 + 0.35 * Math.sin((frame / fps) * Math.PI * 2);

  // Active caption phrase
  const activeCaption = captions.find(
    (c) => frame >= c.startFrame && frame <= c.endFrame
  );
  const capSpring = activeCaption
    ? spring({
        frame: Math.max(0, frame - activeCaption.startFrame),
        fps,
        config: { damping: 16, stiffness: 220 },
      })
    : 0;
  const capFadeOut = activeCaption
    ? interpolate(frame, [activeCaption.endFrame - 4, activeCaption.endFrame], [1, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 0;

  // Closing CTA trust pill (last 5s)
  const ctaStart = Math.max(0, durationInFrames - 5 * fps);
  const ctaSpring =
    frame >= ctaStart
      ? spring({
          frame: frame - ctaStart,
          fps,
          config: { damping: 14, stiffness: 150 },
        })
      : 0;

  return (
    <AbsoluteFill style={{ backgroundColor: "#000", fontFamily: FONT_STACK }}>
      {/* Video Layer with subtle push-in and optional horizontal mirror */}
      <AbsoluteFill
        style={{
          transform: `${mirrorHorizontal ? "scaleX(-1) " : ""}scale(${camScale.toFixed(4)})`,
          transformOrigin: "center 35%",
        }}
      >
        <OffthreadVideo
          src={staticFile(videoFile)}
          style={{ width: "100%", height: "100%", objectFit: "cover" }}
        />
      </AbsoluteFill>

      {/* Top retention progress bar */}
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          width: `${progressPct}%`,
          height: 5,
          background: palette.accentGrad,
        }}
      />

      {/* Persistent Top-Left Glass Badge (after 3.5s) */}
      {badgeText && badgeOpacity > 0.01 && (
        <div
          style={{
            position: "absolute",
            top: 64,
            left: 44,
            opacity: badgeOpacity,
            display: "flex",
            alignItems: "center",
            gap: 12,
            padding: "12px 24px",
            borderRadius: 999,
            backgroundColor: "rgba(16, 16, 22, 0.68)",
            backdropFilter: "blur(10px)",
            border: "1px solid rgba(255, 255, 255, 0.14)",
          }}
        >
          <div
            style={{
              width: 12,
              height: 12,
              borderRadius: "50%",
              backgroundColor: "#F5C754",
              opacity: dotPulse,
            }}
          />
          <span
            style={{
              color: "#FFFFFF",
              fontSize: 26,
              fontWeight: 600,
              letterSpacing: 0.5,
            }}
          >
            {badgeText}
          </span>
        </div>
      )}

      {/* 3.5s Editorial Hook Card (torso safe zone, zero face overlap) */}
      {hookVisible && hookText && (
        <div
          style={{
            position: "absolute",
            top: 1100,
            left: 0,
            right: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 14,
            opacity: hookOpacity,
            transform: `translateY(${hookTranslateY}px)`,
          }}
        >
          {badgeText && (
            <div
              style={{
                padding: "10px 26px",
                borderRadius: 999,
                backgroundColor: palette.accent,
                color: palette.badgeText,
                fontSize: 28,
                fontWeight: 700,
                boxShadow: "0 6px 20px rgba(0,0,0,0.35)",
              }}
            >
              {badgeText}
            </div>
          )}
          <div
            style={{
              padding: "18px 38px",
              borderRadius: 22,
              backgroundColor: palette.cardBg,
              backdropFilter: "blur(12px)",
              border: "1px solid rgba(255, 255, 255, 0.16)",
              color: "#FFFFFF",
              fontSize: 52,
              fontWeight: 800,
              textAlign: "center",
              textShadow: "0 2px 10px rgba(0,0,0,0.6)",
              boxShadow: "0 10px 30px rgba(0,0,0,0.4)",
            }}
          >
            {hookText}
          </div>
        </div>
      )}

      {/* Dynamic Karaoke Subtitles (Douyin safe zone) */}
      {activeCaption && (
        <div
          style={{
            position: "absolute",
            top: 1370,
            left: 48,
            right: 48,
            display: "flex",
            justifyContent: "center",
            opacity: Math.min(capSpring, capFadeOut),
            transform: `scale(${interpolate(capSpring, [0, 1], [0.94, 1])})`,
          }}
        >
          <div
            style={{
              padding: "14px 30px",
              borderRadius: 20,
              backgroundColor: "rgba(16, 16, 22, 0.72)",
              backdropFilter: "blur(10px)",
              border: "1px solid rgba(255, 255, 255, 0.12)",
              display: "flex",
              flexWrap: "wrap",
              justifyContent: "center",
              alignItems: "baseline",
              boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
            }}
          >
            {activeCaption.tokens.map((tok, idx) => {
              const isActive =
                frame >= tok.startFrame && frame <= tok.endFrame;
              const color = isActive
                ? "#FFD65A"
                : tok.highlight
                ? "#FFE082"
                : "#FFFFFF";
              return (
                <span
                  key={idx}
                  style={{
                    color,
                    fontSize: 48,
                    fontWeight: 700,
                    lineHeight: 1.25,
                    display: "inline-block",
                    transform: isActive ? "scale(1.06)" : "scale(1)",
                    textShadow: "0 2px 8px rgba(0,0,0,0.75)",
                  }}
                >
                  {tok.text}
                </span>
              );
            })}
          </div>
        </div>
      )}

      {/* Closing Trust / CTA Pill (last 5s) */}
      {frame >= ctaStart && ctaText && (
        <div
          style={{
            position: "absolute",
            top: 1500,
            left: 0,
            right: 0,
            display: "flex",
            justifyContent: "center",
            opacity: ctaSpring,
            transform: `translateY(${interpolate(ctaSpring, [0, 1], [20, 0])}px)`,
          }}
        >
          <div
            style={{
              padding: "12px 28px",
              borderRadius: 999,
              backgroundColor: "rgba(245, 199, 84, 0.94)",
              color: "#18181C",
              fontSize: 28,
              fontWeight: 700,
              boxShadow: "0 6px 20px rgba(0,0,0,0.35)",
            }}
          >
            {ctaText}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
