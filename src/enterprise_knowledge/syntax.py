"""Shared bounded lexical utilities; no repository or database assumptions."""
import re
IDENT=r'(?:\[[A-Za-z_][\w]*\]|`[A-Za-z_][\w]*`|[A-Za-z_][\w]*)'
NAME=IDENT+r'(?:\s*\.\s*'+IDENT+r')?'
MASK=re.compile(r"--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'",re.S)
DECL=re.compile(r'\bCREATE\s+(?:OR\s+(?:ALTER|REPLACE)\s+)?(TABLE|VIEW|PROCEDURE)\s+('+NAME+r')',re.I)
REF=re.compile(r'\b(FROM|JOIN|REFERENCES|INSERT\s+INTO|UPDATE|DELETE\s+FROM|EXEC(?:UTE)?)\s+('+NAME+r')',re.I)

def mask(text): return MASK.sub(lambda m: ''.join('\n' if c=='\n' else ' ' for c in m.group()),text)
def clean(name): return re.sub(r'\s+','',name).replace('[','').replace(']','').replace('`','').lower()
def line(text,pos): return text.count('\n',0,pos)+1

JAVA_MASK=re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',re.S)
METHOD=re.compile(r'\b(?:public|private|protected)\s+(?:static\s+)?(?:final\s+)?[\w<>,.?\[\] ]+?\s+(\w+)\s*\(')

def java_mask(text): return JAVA_MASK.sub(lambda m: ''.join('\n' if c=='\n' else ' ' for c in m.group()),text)
def matching(text,start,left,right):
    depth=0
    for i in range(start,len(text)):
        if text[i]==left: depth+=1
        elif text[i]==right:
            depth-=1
            if depth==0: return i
    return None

