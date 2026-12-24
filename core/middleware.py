class NoCacheHTMLMiddleware:
    """Prevent browsers/WebViews from caching HTML responses that contain CSRF tokens."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        content_type = response.get("Content-Type", "")
        if "text/html" in content_type and not response.has_header("Cache-Control"):
            response["Cache-Control"] = "no-store, private"
        return response
