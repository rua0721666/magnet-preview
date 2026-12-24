function show(url=''){chrome.tabs.create({url:'http://127.0.0.1:18647/'+'#'+encodeURIComponent(url)})}
chrome.action.onClicked.addListener(()=>show())
chrome.runtime.onInstalled.addListener(()=>chrome.contextMenus.create({id:'preview',title:'快速预览样图',contexts:['link','selection']}))
chrome.contextMenus.onClicked.addListener(i=>show(i.selectionText||i.linkUrl))
