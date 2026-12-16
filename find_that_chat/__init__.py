"""Local-only semantic search for Claude Code and Codex conversations."""
__version__ = '0.2.0'

from .errors import FindThatChatError
from .api import SearchResult, SearchResults, download_model, embed, refresh, search

__all__ = ['search', 'refresh', 'download_model', 'embed', 'SearchResult',
           'SearchResults', 'FindThatChatError']
