/** Existing browser GETs that must work through the private frontend origin. */
export function canProxyRead(pathname: string) {
  return [
    /^\/analysis\/(?:coverage|explorer|teams(?:\/\d+)?|competitions\/[\w-]+|matches\/\d+(?:\/(?:odds|strategy-picks))?)$/,
    /^\/(?:competitions|teams|history|matches(?:\/(?:h2h|today\/previews))?|models(?:\/performance)?)$/,
    /^\/predictions\/(?:summary|top-signals|available|selector-decisions|best|best\/debug)$/,
    /^\/bot-center\/(?:bots\/\d+\/analysis|coliseum\/duel)$/,
    /^\/config\/(?:odds-diagnostics|ranking)$/,
    /^\/publications\/(?:round-accuracy|bot-plan)$/,
  ].some(pattern => pattern.test(pathname));
}
