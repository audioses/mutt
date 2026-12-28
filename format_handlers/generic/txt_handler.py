"""
Handler for plain text (.txt) files with support for various common
localization formats.
"""

import codecs
import locale
import re
from pathlib import Path
from typing import List, Dict, Any, Optional

from ..base.format_handler import FormatHandler, FormatCapabilities, ValidationResult, FormatHandlerError
from ..base.translation_unit import TranslationUnit, TranslationStatus


class TXTHandler(FormatHandler):
    """
    Handles plain text files, attempting to detect and parse common
    localization formats like line-by-line, key-value, and paragraph-based.
    """

    @property
    def format_name(self) -> str:
        return "Plain Text"

    @property
    def file_extensions(self) -> List[str]:
        return [".txt"]

    @property
    def mime_types(self) -> List[str]:
        return ["text/plain"]

    @property
    def format_capabilities(self) -> FormatCapabilities:
        capabilities = FormatCapabilities()
        capabilities.supports_context = True
        capabilities.supports_translation_status = True
        capabilities.preserves_structure = True
        capabilities.supports_placeholders = True
        return capabilities

    def can_handle(self, file_path: Path, content_sample: bytes = None) -> bool:
        """
        Detects if the file is a .txt file.
        Further content-based detection is done during loading.
        """
        return file_path.suffix.lower() in self.file_extensions

    def load(self, file_path: Path, **options) -> List[TranslationUnit]:
        """
        Loads translation units from a plain text file.
        Detects format (line-by-line, key-value, paragraph) automatically.
        """
        encoding = options.get('encoding') or self._detect_encoding(file_path)
        
        try:
            with open(file_path, 'r', encoding=encoding, newline='') as f:
                content = f.read()
                line_ending = f.newlines if isinstance(f.newlines, str) else '\n'
        except (UnicodeDecodeError, PermissionError, IOError) as e:
            raise FormatHandlerError(f"Failed to read {file_path} with encoding {encoding}: {e}") from e

        format_type, separator = self._detect_format(content)
        
        units = []
        if format_type == 'key_value':
            units = self._parse_key_value(content, separator)
        elif format_type == 'paragraph':
            units = self._parse_paragraphs(content)
        else: # Fallback to line-by-line
            units = self._parse_lines(content)

        for unit in units:
            unit.attributes['encoding'] = encoding
            unit.attributes['format_type'] = format_type
            unit.attributes['line_ending'] = line_ending
            if separator:
                unit.attributes['separator'] = separator

        return units

    def save(self, units: List[TranslationUnit], file_path: Path, **options) -> None:
        """
        Saves translation units back to a plain text file, preserving the
        original structure.
        """
        if not units:
            return

        # Use attributes from the first unit to determine saving strategy
        first_unit_attrs = units[0].attributes
        encoding = first_unit_attrs.get('encoding', 'utf-8')
        format_type = first_unit_attrs.get('format_type', 'line-by-line')
        line_ending = first_unit_attrs.get('line_ending', '\n')
        separator = first_unit_attrs.get('separator', ': ')

        try:
            if format_type == 'key_value':
                text = ''.join(self.key_value_line(unit, separator) + '\n' for unit in units)
            else:
                between = '\n\n' if format_type == 'paragraph' else '\n'
                text = between.join(unit.target or unit.source for unit in units)
            text = text.replace('\r\n', '\n').replace('\n', line_ending)
            try:
                data = text.encode(encoding)
            except UnicodeEncodeError:  # e.g. Turkish into a Western European file
                data = text.encode('utf-8')
            Path(file_path).write_bytes(data)  # only once nothing can fail to encode
        except IOError as e:
            raise FormatHandlerError(f"Failed to write to {file_path}: {e}")

    @staticmethod
    def key_value_line(unit: TranslationUnit, separator: str) -> str:
        text = unit.target or unit.source
        # Lines without a key, blank ones too, were loaded under a made-up one.
        if re.fullmatch(r'L\d+_COMMENT', unit.context or ''):
            return text
        return f"{unit.context}{separator}{text}"

    def validate(self, units: List[TranslationUnit]) -> ValidationResult:
        """
        Validates that the text units are consistent.
        """
        result = super().validate(units)
        if not units:
            return result

        first_unit_attrs = units[0].attributes
        format_type = first_unit_attrs.get('format_type')

        for i, unit in enumerate(units, 1):
            if unit.attributes.get('format_type') != format_type:
                result.add_warning(f"Unit {i} has a different format type than the first unit.")
            if format_type == 'key_value' and not unit.context:
                 result.add_warning(f"Unit {i} is missing a key for key-value format.")
        
        return result

    def _detect_encoding(self, file_path: Path) -> str:
        """The BOM's encoding, else UTF-8, else the Windows ANSI code page."""
        raw_data = Path(file_path).read_bytes()
        if raw_data.startswith(codecs.BOM_UTF8):
            return 'utf-8-sig'
        if raw_data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return 'utf-16'
        if b'\0' in raw_data:
            raise FormatHandlerError(f"File {file_path} appears to be binary. Cannot be processed as plain text.")
        for encoding in ('utf-8', locale.getpreferredencoding(False)):
            try:
                raw_data.decode(encoding)
                return encoding
            except UnicodeDecodeError:
                continue
        return 'latin-1'

    def _detect_format(self, content: str) -> (str, Optional[str]):
        """Analyzes content to determine the most likely text format."""
        lines = content.splitlines()
        if not lines:
            return 'line-by-line', None

        # Check for key-value patterns
        key_value_pattern = re.compile(r'^\s*([^:=]+)\s*([:=])\s*(.*)$')
        key_value_count = 0
        separators = {}
        for line in lines[:50]: # Check first 50 lines
            if not line.strip(): continue
            match = key_value_pattern.match(line)
            if match:
                key_value_count += 1
                sep = match.group(2)
                separators[sep] = separators.get(sep, 0) + 1

        if key_value_count / (len([l for l in lines[:50] if l.strip()]) or 1) > 0.6:
            # More than 60% of lines look like key-value pairs
            dominant_separator = max(separators, key=separators.get) if separators else ':'
            return 'key_value', dominant_separator + ' '

        # Check for paragraphs (separated by blank lines)
        if '\n\n' in content or '\r\n\r\n' in content:
            return 'paragraph', None

        return 'line-by-line', None

    def _parse_lines(self, content: str) -> List[TranslationUnit]:
        """Parses content as a simple list of lines."""
        units = []
        lines = content.splitlines()
        for i, line in enumerate(lines):
            unit = TranslationUnit()
            unit.id = str(i + 1)
            unit.source = line
            unit.context = f"Line {i + 1}"
            unit.status = TranslationStatus.NEW
            units.append(unit)
        return units

    def _parse_key_value(self, content: str, separator: str) -> List[TranslationUnit]:
        """Parses content as key-value pairs."""
        units = []
        lines = content.splitlines()
        for i, line in enumerate(lines):
            unit = TranslationUnit()
            unit.id = str(i + 1)
            if separator.strip() in line:
                key, _, value = line.partition(separator.strip())
                unit.source = value.strip()
                unit.context = key.strip()
            else:
                # Preserve lines that don't match the format (e.g., comments, empty lines)
                unit.source = line 
                unit.context = f"L{i+1}_COMMENT" # Special context for non-kv lines
            
            unit.status = TranslationStatus.NEW if unit.source else TranslationStatus.TRANSLATED
            units.append(unit)
        return units

    def _parse_paragraphs(self, content: str) -> List[TranslationUnit]:
        """Parses content as paragraphs separated by blank lines."""
        units = []
        # Normalize line endings for consistent splitting
        content = content.replace('\r\n', '\n').replace('\r', '\n')
        paragraphs = content.split('\n\n')
        for i, para in enumerate(paragraphs):
            if not para.strip():
                continue
            unit = TranslationUnit()
            unit.id = str(i + 1)
            unit.source = para.strip()
            unit.context = f"Paragraph {i + 1}"
            unit.status = TranslationStatus.NEW
            units.append(unit)
        return units