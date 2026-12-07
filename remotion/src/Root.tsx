import React from "react";
import { Composition } from "remotion";
import { DouyinClip, DouyinClipProps } from "./DouyinClip";

const defaultProps: DouyinClipProps = {
  videoFile: "clip_01_base.mp4",
  fps: 30,
  durationInFrames: 900,
  hookText: "直播间好物实测对比：细节一眼看懂",
  badgeText: "源头品质实拍 · 现货直发",
  ctaText: "现货直发 · 7天无理由 · 运费险",
  captions: [],
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="DouyinClip"
      component={DouyinClip}
      durationInFrames={900}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={defaultProps}
      calculateMetadata={({ props }) => ({
        durationInFrames: props.durationInFrames || 900,
        fps: props.fps || 30,
      })}
    />
  );
};
