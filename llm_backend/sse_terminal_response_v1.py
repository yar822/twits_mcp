"""Finite SSE completion without waiting for HTTP EOF after a terminal model event."""
import http.client
import json


def terminal(stream):
    # Inspect only complete SSE frames, never text fragments or quoted event names.
    text=stream.decode('utf8',errors='replace').replace('\r\n','\n')
    frames=text.split('\n\n')[:-1]
    opened=set();closed=set();started=False
    for frame in frames:
        data='\n'.join(line[5:].lstrip() for line in frame.splitlines() if line.startswith('data:'))
        if not data:continue
        try:event=json.loads(data)
        except ValueError:continue
        kind=event.get('type')
        if kind=='message_start':started=True
        elif kind=='content_block_start':opened.add(event['index'])
        elif kind=='content_block_stop':closed.add(event['index'])
        elif kind=='message_stop' and started:return True
        elif (kind=='message_delta' and started and opened and opened<=closed
              and event.get('delta',{}).get('stop_reason') in ('end_turn','max_tokens','stop_sequence')):
            return True
    return False


class TerminalResponse:
    def __init__(self,response):
        self.response=response;self.data=bytearray();self.complete=False
    def __getattr__(self,name):return getattr(self.response,name)
    def read1(self,size):
        if self.complete:return b''
        chunk=self.response.read1(size)
        self.data.extend(chunk);self.complete=terminal(bytes(self.data))
        return chunk
    def isclosed(self):return self.complete or self.response.isclosed()


class TerminalConnection(http.client.HTTPSConnection):
    def getresponse(self):return TerminalResponse(super().getresponse())
