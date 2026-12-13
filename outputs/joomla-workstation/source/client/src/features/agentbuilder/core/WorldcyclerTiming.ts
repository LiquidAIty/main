/**
 * Entity: Agent Builder
 * Relationship: Calculates the local Watcalendar date, solar transition windows and the lunar phase sampled at each transition.
 */

import referenceLocationData from './assets/mooncycler/time-zone-coordinates.json?raw';

const RADIANS = Math.PI / 180;
const DAY_MS = 86_400_000;
const WAT_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'Sol', 'July',
  'August', 'September', 'October', 'November', 'December'];

export function watDate(year: number, month: number, day: number): string {
  if (month === 4 && day === 27) return `Day Out of Time, ${year}`;
  if (month === 2 && day === 29) return `Leap Day, ${year}`;
  const start = Date.UTC(year, 0, 1);
  let ordinal = (Date.UTC(year, month - 1, day) - start) / DAY_MS;
  if ((Date.UTC(year + 1, 0, 1) - start) / DAY_MS === 366 && month > 2) ordinal--;
  if (month > 4 || (month === 4 && day > 27)) ordinal--;
  return `${ordinal % 28 + 1} ${WAT_MONTHS[Math.floor(ordinal / 28)]} ${year}`;
}
const MINUTE_MS = 60_000;
const HORIZON = Math.sin(-.833 * RADIANS);
const referenceLocations = JSON.parse(referenceLocationData) as Record<string, readonly [number, number]>;

export type WorldcyclerReference = { timeZone: string; latitude: number; longitude: number };

export function worldcyclerReference(timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone): WorldcyclerReference | undefined {
  if (!Object.hasOwn(referenceLocations, timeZone)) return undefined;
  const [latitude, longitude] = referenceLocations[timeZone];
  return { timeZone, latitude, longitude };
}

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

/** Sine of geometric solar altitude at the time-zone reference, using NOAA GML's equations. */
function solarAltitude(epoch: number, location: WorldcyclerReference): number {
  const year = new Date(epoch).getUTCFullYear();
  const start = Date.UTC(year, 0, 1);
  const daysInYear = (Date.UTC(year + 1, 0, 1) - start) / DAY_MS;
  const days = (epoch - start) / DAY_MS;
  const gamma = (2 * Math.PI / daysInYear) * (days - .5);
  const equationMinutes = 229.18 * (.000075 + .001868 * Math.cos(gamma) - .032077 * Math.sin(gamma)
    - .014615 * Math.cos(2 * gamma) - .040849 * Math.sin(2 * gamma));
  const declination = .006918 - .399912 * Math.cos(gamma) + .070257 * Math.sin(gamma)
    - .006758 * Math.cos(2 * gamma) + .000907 * Math.sin(2 * gamma)
    - .002697 * Math.cos(3 * gamma) + .00148 * Math.sin(3 * gamma);
  const observerLatitude = location.latitude * RADIANS;
  const utcMinutes = (days % 1) * 1440;
  const hourAngle = ((utcMinutes + equationMinutes) / 4 + location.longitude - 180) * RADIANS;
  return Math.sin(observerLatitude) * Math.sin(declination)
    + Math.cos(observerLatitude) * Math.cos(declination) * Math.cos(hourAngle);
}

type SolarCrossing = { at: number; sunrise: boolean };
type WorldcyclerEclipse = SolarCrossing & { start: number; end: number; phase01: number };

export type WorldcyclerFrame = {
  phase01: number;
  day: boolean;
  eclipse?: { progress: number; sunrise: boolean };
  nextAt: number;
};

function crossingTime(low: number, high: number, rising: boolean, location: WorldcyclerReference): number {
  while (high - low > 250) {
    const middle = (low + high) / 2;
    if ((solarAltitude(middle, location) < HORIZON) === rising) low = middle;
    else high = middle;
  }
  return Math.round((low + high) / 2);
}

function solarExtremum(center: number, highPoint: boolean, location: WorldcyclerReference): number {
  let low = center - 2 * 60 * MINUTE_MS;
  let high = center + 2 * 60 * MINUTE_MS;
  while (high - low > 1000) {
    const third = (high - low) / 3;
    const left = low + third;
    const right = high - third;
    if ((solarAltitude(left, location) < solarAltitude(right, location)) === highPoint) low = left;
    else high = right;
  }
  return (low + high) / 2;
}

function crossingsForDay(day: number, location: WorldcyclerReference): SolarCrossing[] {
  const midnight = day * DAY_MS - location.longitude * 4 * MINUTE_MS;
  const low = solarExtremum(midnight, false, location);
  const high = solarExtremum(midnight + DAY_MS / 2, true, location);
  if (solarAltitude(high, location) <= HORIZON) return [];
  const nextLow = solarExtremum(midnight + DAY_MS, false, location);
  const crossings: SolarCrossing[] = [];
  if (solarAltitude(low, location) < HORIZON) {
    crossings.push({ at: crossingTime(low, high, true, location), sunrise: true });
  }
  if (solarAltitude(nextLow, location) < HORIZON) {
    crossings.push({ at: crossingTime(high, nextLow, false, location), sunrise: false });
  }
  return crossings;
}

/** Includes the surrounding solar transitions even during long polar days or nights. */
export function worldcyclerEclipses(epoch: number, location: WorldcyclerReference): WorldcyclerEclipse[] {
  const day = Math.floor((epoch + location.longitude * 4 * MINUTE_MS) / DAY_MS);
  const nearby = [-2, -1, 0, 1, 2].flatMap(offset => crossingsForDay(day + offset, location));
  const before = nearby.filter(event => event.at <= epoch);
  const after = nearby.filter(event => event.at > epoch);
  for (let offset = 3; before.length < 2 && offset <= 370; offset++) {
    before.unshift(...crossingsForDay(day - offset, location));
  }
  for (let offset = 3; after.length < 2 && offset <= 370; offset++) {
    after.push(...crossingsForDay(day + offset, location));
  }
  const crossings = [...before, ...after];
  return crossings.map((event, index) => {
    const previous = crossings[index - 1];
    const next = crossings[index + 1];
    // A short polar day or night may cut the 30-minute windows down to their shared midpoint.
    const half = Math.min(15 * MINUTE_MS, previous ? (event.at - previous.at) / 2 : Infinity,
      next ? (next.at - event.at) / 2 : Infinity);
    return {
      start: event.at - half,
      end: event.at + half,
      at: event.at,
      sunrise: event.sunrise,
      phase01: worldViewMoonPhase(new Date(event.at)),
    };
  });
}

export function worldcyclerFrameAt(at: number, events: readonly WorldcyclerEclipse[], reducedMotion: boolean): WorldcyclerFrame {
  const previous = events.reduce<WorldcyclerEclipse | undefined>(
    (latest, event) => event.end <= at ? event : latest, undefined);
  const crossing = events.find(event => event.start <= at && at < event.end);
  if (crossing) {
    const progress = (at - crossing.start) / (crossing.end - crossing.start);
    const incoming = reducedMotion ? at >= crossing.at : progress >= .5;
    const owner = incoming ? crossing : previous ?? crossing;
    if (reducedMotion) {
      return { phase01: owner.phase01, day: incoming ? crossing.sunrise : !crossing.sunrise,
        nextAt: at < crossing.at ? crossing.at : crossing.end };
    }
    // The edge advances in subpixel steps while twilight is in progress.
    const steps = 448;
    const nextProgress = (Math.floor(progress * steps) + 1) / steps;
    return {
      phase01: owner.phase01,
      day: incoming ? crossing.sunrise : !crossing.sunrise,
      eclipse: { progress, sunrise: crossing.sunrise },
      nextAt: crossing.start + nextProgress * (crossing.end - crossing.start),
    };
  }
  const next = events.find(event => event.start > at);
  return {
    phase01: previous?.phase01 ?? worldViewMoonPhase(new Date(at)),
    day: previous?.sunrise ?? false,
    nextAt: next?.start ?? at + 2 * MINUTE_MS,
  };
}
