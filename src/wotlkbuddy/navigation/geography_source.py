"""Local realm geography discovery and bounded tile reads."""
import os
from pathlib import Path
import tarfile


def geography_directory():
    """An explicit override never silently switches to a different realm."""
    override=os.environ.get('WOTLKBUDDY_GEOGRAPHY_ROOT')
    if override:
        root=Path(override).expanduser()
        return root if root.is_dir() else None
    for parent in Path(__file__).resolve().parents:
        root=parent/'datadb'/'geography'
        if root.is_dir():
            return root
    return None


def read_member(source, name, max_bytes):
    """Read a single bounded member from a directory or historical archive."""
    source=Path(source)
    if source.is_dir():
        with (source/name).open('rb') as stream:
            data=stream.read(max_bytes+1)
    else:
        with tarfile.open(source,'r:gz') as tar:
            member=tar.getmember(name)
            if not member.isfile() or member.size>max_bytes:
                raise ValueError('Invalid geography member size or type')
            stream=tar.extractfile(member)
            if stream is None:
                raise ValueError('Unreadable geography member')
            data=stream.read(max_bytes+1)
            if len(data)!=member.size:
                raise ValueError('Truncated geography member')
    if len(data)>max_bytes:
        raise ValueError('Geography member exceeds size limit')
    return data
