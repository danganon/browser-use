"""Parse WDA accessibility tree XML into EnhancedDOMTreeNode structures."""

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

from browser_use.dom.views import DOMRect, EnhancedDOMTreeNode, NodeType, SimplifiedNode

# XCUIElementType → HTML-like tag mapping
ELEMENT_TYPE_MAP: dict[str, str] = {
	'XCUIElementTypeButton': 'BUTTON',
	'XCUIElementTypeTextField': 'INPUT',
	'XCUIElementTypeSecureTextField': 'INPUT',
	'XCUIElementTypeTextView': 'TEXTAREA',
	'XCUIElementTypeStaticText': 'SPAN',
	'XCUIElementTypeImage': 'IMG',
	'XCUIElementTypeLink': 'A',
	'XCUIElementTypeSwitch': 'INPUT',
	'XCUIElementTypeSlider': 'INPUT',
	'XCUIElementTypeTable': 'TABLE',
	'XCUIElementTypeCell': 'TR',
	'XCUIElementTypeNavigationBar': 'NAV',
	'XCUIElementTypeTabBar': 'NAV',
	'XCUIElementTypeAlert': 'DIALOG',
	'XCUIElementTypeOther': 'DIV',
	'XCUIElementTypeApplication': 'BODY',
	'XCUIElementTypeWindow': 'DIV',
	'XCUIElementTypeScrollView': 'DIV',
	'XCUIElementTypeWebView': 'IFRAME',
}

# Types that get special HTML attributes
ELEMENT_SUBTYPE_ATTRS: dict[str, dict[str, str]] = {
	'XCUIElementTypeSecureTextField': {'type': 'password'},
	'XCUIElementTypeSwitch': {'type': 'checkbox'},
	'XCUIElementTypeSlider': {'type': 'range'},
	'XCUIElementTypeTabBar': {'role': 'tablist'},
	'XCUIElementTypeScrollView': {'scrollable': 'true'},
}

# Interactive element types that should get a selector index
INTERACTIVE_TYPES = frozenset({
	'XCUIElementTypeButton',
	'XCUIElementTypeTextField',
	'XCUIElementTypeSecureTextField',
	'XCUIElementTypeTextView',
	'XCUIElementTypeLink',
	'XCUIElementTypeSwitch',
	'XCUIElementTypeSlider',
	'XCUIElementTypeCell',
	'XCUIElementTypeSearchField',
	'XCUIElementTypeSegmentedControl',
	'XCUIElementTypePicker',
	'XCUIElementTypeDatePicker',
	'XCUIElementTypeToggle',
	'XCUIElementTypeTab',
})


@dataclass
class IOSElementNode:
	"""Intermediate representation of an iOS UI element parsed from WDA XML."""

	element_type: str
	label: str | None = None
	name: str | None = None
	value: str | None = None
	enabled: bool = True
	visible: bool = True
	accessible: bool = False
	x: float = 0.0
	y: float = 0.0
	width: float = 0.0
	height: float = 0.0
	uid: str | None = None
	children: list['IOSElementNode'] = field(default_factory=list)
	raw_attribs: dict[str, str] = field(default_factory=dict)


def parse_ios_source_xml(xml_string: str) -> IOSElementNode:
	"""Parse WDA XML source into intermediate iOS element tree."""
	root = ET.fromstring(xml_string)
	return _parse_xml_element(root)


def _parse_xml_element(element: ET.Element) -> IOSElementNode:
	"""Recursively parse an XML element into an IOSElementNode."""
	attribs = element.attrib

	node = IOSElementNode(
		element_type=element.tag,
		label=attribs.get('label') or None,
		name=attribs.get('name') or None,
		value=attribs.get('value') or None,
		enabled=attribs.get('enabled', 'true').lower() == 'true',
		visible=attribs.get('visible', 'true').lower() == 'true',
		accessible=attribs.get('accessible', 'false').lower() == 'true',
		x=float(attribs.get('x', 0)),
		y=float(attribs.get('y', 0)),
		width=float(attribs.get('width', 0)),
		height=float(attribs.get('height', 0)),
		uid=attribs.get('uid') or attribs.get('rawIdentifier') or None,
		raw_attribs=dict(attribs),
	)

	for child_elem in element:
		node.children.append(_parse_xml_element(child_elem))

	return node



def ios_element_to_dom_node(
	element: IOSElementNode,
	node_counter: list[int],
	target_id: str = 'ios-main',
	parent: EnhancedDOMTreeNode | None = None,
) -> EnhancedDOMTreeNode:
	"""Map a single iOS element to an EnhancedDOMTreeNode."""
	node_id = node_counter[0]
	node_counter[0] += 1

	# Map element type to HTML tag
	html_tag = ELEMENT_TYPE_MAP.get(element.element_type, 'DIV')

	# Build attributes
	attributes: dict[str, str] = {}

	# Add subtype-specific attributes
	if element.element_type in ELEMENT_SUBTYPE_ATTRS:
		attributes.update(ELEMENT_SUBTYPE_ATTRS[element.element_type])

	# Map iOS attributes to HTML-like attributes
	text_label = element.label or element.name
	if text_label:
		attributes['aria-label'] = text_label

	if element.value is not None and element.value != '':
		attributes['value'] = str(element.value)

	if not element.enabled:
		attributes['disabled'] = 'true'

	# Build position rect
	absolute_position = DOMRect(
		x=element.x,
		y=element.y,
		width=element.width,
		height=element.height,
	)

	# Use sequential node_id as backend_node_id so the serializer shows [0], [1], etc.
	backend_id = node_id

	# Determine node_value (text content)
	node_value = ''
	if html_tag in ('SPAN', 'A') and text_label:
		node_value = text_label

	# Determine scrollability
	is_scrollable = element.element_type in ('XCUIElementTypeScrollView', 'XCUIElementTypeTable')

	dom_node = EnhancedDOMTreeNode(
		node_id=node_id,
		backend_node_id=backend_id,
		node_type=NodeType.ELEMENT_NODE,
		node_name=html_tag,
		node_value=node_value,
		attributes=attributes,
		is_scrollable=is_scrollable,
		is_visible=element.visible,
		absolute_position=absolute_position,
		target_id=target_id,
		frame_id=None,
		session_id=None,
		content_document=None,
		shadow_root_type=None,
		shadow_roots=None,
		parent_node=parent,
		children_nodes=[],
		ax_node=None,
		snapshot_node=None,
	)

	# Recursively convert children
	children = []
	for child_elem in element.children:
		child_node = ios_element_to_dom_node(child_elem, node_counter, target_id, dom_node)
		children.append(child_node)
	dom_node.children_nodes = children

	return dom_node


def _should_include_in_selector_map(element: IOSElementNode) -> bool:
	"""Determine if an element should get an index in the selector map."""
	# Must be visible
	if not element.visible:
		return False

	# Must have nonzero size
	if element.width <= 0 or element.height <= 0:
		return False

	# Accessible elements get included
	if element.accessible:
		return True

	# Known interactive types always get included
	if element.element_type in INTERACTIVE_TYPES:
		return True

	return False


def build_dom_tree(root: IOSElementNode, target_id: str = 'ios-main') -> tuple[EnhancedDOMTreeNode, dict[int, EnhancedDOMTreeNode]]:
	"""Convert iOS element tree to EnhancedDOMTreeNode tree + selector_map.

	Returns:
		(root_node, selector_map) where selector_map maps backend_node_id
		to interactive/visible elements (matching what the serializer displays).
	"""
	node_counter = [0]
	dom_root = ios_element_to_dom_node(root, node_counter, target_id)

	# Build selector map keyed by backend_node_id (matches what serializer displays)
	selector_map: dict[int, EnhancedDOMTreeNode] = {}

	def _walk_and_index(dom_node: EnhancedDOMTreeNode, ios_node: IOSElementNode) -> None:
		if _should_include_in_selector_map(ios_node):
			selector_map[dom_node.backend_node_id] = dom_node

		# Walk children in parallel
		ios_children = ios_node.children
		dom_children = dom_node.children_nodes or []
		for ios_child, dom_child in zip(ios_children, dom_children):
			_walk_and_index(dom_child, ios_child)

	_walk_and_index(dom_root, root)

	return dom_root, selector_map


def build_simplified_tree(dom_root: EnhancedDOMTreeNode, selector_map: dict[int, EnhancedDOMTreeNode]) -> SimplifiedNode:
	"""Build a SimplifiedNode tree for DOM serialization."""
	interactive_nodes = set(id(n) for n in selector_map.values())

	def _simplify(node: EnhancedDOMTreeNode) -> SimplifiedNode:
		children = []
		for child in node.children_nodes or []:
			children.append(_simplify(child))

		return SimplifiedNode(
			original_node=node,
			children=children,
			should_display=node.is_visible or False,
			is_interactive=id(node) in interactive_nodes,
		)

	return _simplify(dom_root)
