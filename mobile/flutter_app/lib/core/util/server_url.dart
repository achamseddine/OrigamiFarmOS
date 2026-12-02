/// A path the farm server answered (a signed photo link, `/api/v1/...`) as a
/// full address on that same server: the tablet and the browser both know
/// the server only by the API address they use (ADR-009).
String resolveServerPath(String apiBaseUrl, String path) {
  if (!path.startsWith('/')) return path;
  return Uri.parse(apiBaseUrl).resolve(path).toString();
}
