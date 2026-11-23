/**
 * Entity: Agent Builder
 * Relationship: This file calculates the WorldView rail's lunar phase and time-zone daylight and renders its night hemisphere.
 */

import { useEffect, useRef, useState } from 'react';
import earthTextureUrl from './assets/mooncycler/earth-blue-marble.jpg?url';
import timeZoneCoordinateData from './assets/mooncycler/time-zone-coordinates.json?raw';

const RADIANS = Math.PI / 180;
const DAY_MS = 86_400_000;
const GLOBE_PIXELS = 112;
const GLOBE_RADIUS = GLOBE_PIXELS * .495;
// IANA tzdb 2026f zone.tab and backward supply the reference coordinates in degrees.
const timeZoneCoordinates = JSON.parse(timeZoneCoordinateData) as Readonly<Record<string, readonly number[]>>;

// Principal longitude terms from Meeus, Astronomical Algorithms, 2nd ed., ch. 47.
// Each row gives degrees, then the multiples of D, M, M′, and F.
const LUNAR_LONGITUDE_TERMS = [
  [6.288774, 0, 0, 1, 0], [1.274027, 2, 0, -1, 0], [.658314, 2, 0, 0, 0],
  [.213618, 0, 0, 2, 0], [-.185116, 0, 1, 0, 0], [-.114332, 0, 0, 0, 2],
  [.058793, 2, 0, -2, 0], [.057066, 2, -1, -1, 0], [.053322, 2, 0, 1, 0],
  [.045758, 2, -1, 0, 0], [-.040923, 0, 1, -1, 0], [-.034720, 1, 0, 0, 0],
  [-.030383, 0, 1, 1, 0], [.015327, 2, 0, 0, -2], [-.012528, 0, 0, 1, 2],
  [.010980, 0, 0, 1, -2], [.010675, 4, 0, -1, 0], [.010034, 0, 0, 3, 0],
  [.008548, 4, 0, -2, 0], [-.007888, 2, 1, -1, 0], [-.006766, 2, 1, 0, 0],
];

/** Geocentric Moon–Sun longitude difference as a turn, with principal orbital corrections. */
export function worldViewMoonPhase(at: Date): number {
  const centuries = (at.getTime() - Date.UTC(2000, 0, 1, 12)) / DAY_MS / 36_525;
  const elongation = 297.8501921 + 445267.1114034 * centuries;
  const sunAnomaly = 357.5291092 + 35999.0502909 * centuries;
  const moonAnomaly = 134.9633964 + 477198.8675055 * centuries;
  const latitudeArgument = 93.272095 + 483202.0175233 * centuries;
  let moonCorrection = 0;
  for (const [amplitude, d, m, moon, f] of LUNAR_LONGITUDE_TERMS) {
    const argument = d * elongation + m * sunAnomaly + moon * moonAnomaly + f * latitudeArgument;
    moonCorrection += amplitude * Math.sin(argument * RADIANS);
  }
  const sunCorrection = 1.914602 * Math.sin(sunAnomaly * RADIANS)
    + .019993 * Math.sin(2 * sunAnomaly * RADIANS) + .000289 * Math.sin(3 * sunAnomaly * RADIANS);
  return (((elongation + moonCorrection - sunCorrection) % 360 + 360) % 360) / 360;
}

/** Antipode of the subsolar point from NOAA GML's general solar position equations. */
export function nightHemisphere(at: Date): { latitude: number; longitude: number } {
  const year = at.getUTCFullYear();
  const start = Date.UTC(year, 0, 1);
  const daysInYear = (Date.UTC(year + 1, 0, 1) - start) / DAY_MS;
  const days = (at.getTime() - start) / DAY_MS;
  const gamma = (2 * Math.PI / daysInYear) * (days - .5);
  const equationMinutes = 229.18 * (.000075 + .001868 * Math.cos(gamma) - .032077 * Math.sin(gamma)
    - .014615 * Math.cos(2 * gamma) - .040849 * Math.sin(2 * gamma));
  const declination = .006918 - .399912 * Math.cos(gamma) + .070257 * Math.sin(gamma)
    - .006758 * Math.cos(2 * gamma) + .000907 * Math.sin(2 * gamma)
    - .002697 * Math.cos(3 * gamma) + .00148 * Math.sin(3 * gamma);
  const utcMinutes = (days % 1) * 1440;
  return { latitude: -declination, longitude: -(utcMinutes + equationMinutes) * RADIANS / 4 };
}

/** Approximate sunrise and sunset for the browser time zone's IANA reference location. */
export function worldViewDaylight(at: Date, timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone): boolean {
  // Offset-only and unknown zones do not identify a reference location. Keep the craters visible.
  if (!Object.hasOwn(timeZoneCoordinates, timeZone)) return false;

  const [latitude, longitude] = timeZoneCoordinates[timeZone];
  const observerLatitude = latitude * RADIANS;
  const observerLongitude = longitude * RADIANS;
  const midnight = nightHemisphere(at);
  const solarAltitudeSine = -(Math.sin(observerLatitude) * Math.sin(midnight.latitude)
    + Math.cos(observerLatitude) * Math.cos(midnight.latitude) * Math.cos(observerLongitude - midnight.longitude));
  // NOAA's apparent sunrise and sunset threshold includes refraction and the solar disk.
  return solarAltitudeSine >= Math.sin(-.833 * RADIANS);
}

export function NightHemisphereEarth({ at, landVisibility }: { at: Date; landVisibility: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [texture, setTexture] = useState<ImageData>();

  useEffect(() => {
    // NASA Earth Observatory, Blue Marble: Next Generation, November 2004 MODIS composite.
    const image = new Image();
    image.onload = () => {
      const source = document.createElement('canvas');
      source.width = image.naturalWidth;
      source.height = image.naturalHeight;
      const context = source.getContext('2d');
      if (!context) return;
      context.drawImage(image, 0, 0);
      setTexture(context.getImageData(0, 0, source.width, source.height));
    };
    image.src = earthTextureUrl;
    return () => { image.onload = null; };
  }, []);

  useEffect(() => {
    if (!texture) return;
    const context = canvas.current?.getContext('2d');
    if (!context) return;
    const { latitude, longitude } = nightHemisphere(at);
    const sinLatitude = Math.sin(latitude);
    const cosLatitude = Math.cos(latitude);
    const { width, height, data } = texture;
    const pixels = context.createImageData(GLOBE_PIXELS, GLOBE_PIXELS);

    // Inverse orthographic projection. The camera is directly above solar midnight.
    for (let row = 0; row < GLOBE_PIXELS; row++) {
      const y = (GLOBE_PIXELS / 2 - row - .5) / GLOBE_RADIUS;
      for (let column = 0; column < GLOBE_PIXELS; column++) {
        const x = (column + .5 - GLOBE_PIXELS / 2) / GLOBE_RADIUS;
        const distanceSquared = x * x + y * y;
        if (distanceSquared >= 1) continue;
        const z = Math.sqrt(1 - distanceSquared);
        const mapLatitude = Math.asin(y * cosLatitude + z * sinLatitude);
        const mapLongitude = longitude + Math.atan2(x, z * cosLatitude - y * sinLatitude);
        const mapU = ((mapLongitude / (2 * Math.PI) + 1.5) % 1 + 1) % 1;
        const mapX = Math.floor(mapU * width);
        const mapY = Math.min(height - 1, Math.floor((.5 - mapLatitude / Math.PI) * height));
        const sourceOffset = (mapY * width + mapX) * 4;
        const red = data[sourceOffset];
        const green = data[sourceOffset + 1];
        const blue = data[sourceOffset + 2];
        const land = Math.max(0, Math.min(1, (red + green - 1.2 * blue) / 55)) * landVisibility;
        const glow = .70 + .16 * z + .15 * y - .12 * x;
        const edge = 1 - z;
        const offset = (row * GLOBE_PIXELS + column) * 4;
        pixels.data[offset] = (19 + land * (32 + .38 * red) + 12 * edge) * glow;
        pixels.data[offset + 1] = (97 + land * (9 + .39 * green) + 46 * edge) * glow;
        pixels.data[offset + 2] = (144 + land * (.22 * blue - 63) + 39 * edge) * glow;
        pixels.data[offset + 3] = Math.min(255, (1 - Math.sqrt(distanceSquared)) * GLOBE_RADIUS * 255);
      }
    }
    context.putImageData(pixels, 0, 0);
  }, [at, landVisibility, texture]);

  return <canvas ref={canvas} width={GLOBE_PIXELS} height={GLOBE_PIXELS} aria-hidden="true"
    style={{ width: 28, height: 28, display: 'block', clipPath: 'circle(49.5%)', background: '#164b68' }} />;
}
