"""One local click with real Dexter and minimized Edge. No Codex or remote chat."""
import sys
import time
from client import SYSTEM
from browser import Browser
from fixture import local_site
from job import checked
from edge_harness import Relay
from fast import FastPointer

def main():
    with local_site() as (home, stats), Browser(True) as b:
        metrics = {}
        relay = Relay(standalone=True, pointer=FastPointer(lambda: 0, metrics))
        relay.thread.start()
        try:
            b.command('open', url=home)
            text = 'какой горшок выбрать для базилика?'
            result = b.command('chat', relay=relay.url, id='local', text=text,
                               expected=home, deadline=int((time.time()+120)*1000))
            b.command('open', url=home)
            checked(b, home, [text])
            b.check()
            if (result['status'] != 'answered' or stats['posts'] != 1
                    or b.foreground or b.command('stats')['clicks'] != 1):
                raise RuntimeError('Unexpected delivery or window state')
            print('One verified local message, foreground samples:', b.foreground,
                  'restores:', b.command('stats')['restores'], metrics['inference'])
        finally:
            relay.finish()

if __name__ == '__main__':
    main()
