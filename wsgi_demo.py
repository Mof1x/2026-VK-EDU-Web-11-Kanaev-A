import json
from urllib.parse import parse_qsl


MAX_BODY_BYTES = 64 * 1024
MAX_FIELDS = 1000


def respond(start_response, status, data, extra_headers=()):
    body = json.dumps(data, ensure_ascii=False).encode('utf-8')
    start_response(status, [
        ('Content-Type', 'application/json; charset=utf-8'),
        ('Content-Length', str(len(body))),
        *extra_headers,
    ])
    return [body]


def application(environ, start_response):
    method = environ['REQUEST_METHOD']
    if method not in ('GET', 'POST'):
        return respond(start_response, '405 Method Not Allowed', {'error': 'Use GET or POST'}, [('Allow', 'GET, POST')])

    try:
        get_parameters = parse_qsl(
            environ.get('QUERY_STRING', ''), keep_blank_values=True, max_num_fields=MAX_FIELDS, errors='strict',
        )
        post_parameters = []
        if method == 'POST':
            media_type = environ.get('CONTENT_TYPE', '').partition(';')[0].strip().lower()
            if media_type != 'application/x-www-form-urlencoded':
                return respond(start_response, '415 Unsupported Media Type', {'error': 'Use a URL-encoded form'})

            length = environ.get('CONTENT_LENGTH', '')
            if not length:
                return respond(start_response, '411 Length Required', {'error': 'Send Content-Length'})
            if not length.isascii() or not length.isdecimal():
                raise ValueError('Invalid Content-Length')
            length = int(length)
            if length > MAX_BODY_BYTES:
                return respond(start_response, '413 Content Too Large', {'error': 'Form is too large'})

            body = environ['wsgi.input'].read(length)
            if len(body) != length:
                raise ValueError('Incomplete body')
            post_parameters = parse_qsl(
                body.decode('utf-8'), keep_blank_values=True, max_num_fields=MAX_FIELDS, errors='strict',
            )
    except ValueError:
        return respond(start_response, '400 Bad Request', {'error': 'Invalid or too many parameters'})

    return respond(start_response, '200 OK', {'GET': get_parameters, 'POST': post_parameters})
