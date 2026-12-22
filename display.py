"""Offscreen Mesa view of Isaac's rigid link transforms."""
from io import BytesIO
from xml.etree import ElementTree

import moderngl as gl
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
import trimesh
import wrist
import tabletop

camera_vs = """#version 330
uniform mat4 vp, model;
in vec3 pos, norm;
in vec2 uv;
out vec2 st;
out vec3 point, normal, local;
void main() {
    point = (model*vec4(pos,1)).xyz;
    normal = mat3(model)*norm;
    local = pos;
    st = uv;
    gl_Position = vp*vec4(point,1);
}"""
shadow_vs = """#version 330
in vec3 pos;
uniform mat4 mvp;
void main() { gl_Position=mvp*vec4(pos,1); }"""


def matrix(r, t):
    m = np.eye(4)
    m[:3,:3] = r
    m[:3,3] = t
    return m


def look(eye, aim):
    def unit(a):
        return a / np.linalg.norm(a)
    z = unit(eye - np.array(aim))
    x = unit(np.cross([0.,0.,1.], z))
    axes = np.stack((x, np.cross(z,x), z))
    return matrix(axes, -axes @ eye)


def write(shader, key, m):
    shader[key].write(m.T.astype('f4').tobytes())


def link_offset(node):
    tag = node.find("origin")
    if tag is None:
        return np.eye(4)
    return matrix(Rotation.from_euler("xyz", np.fromstring(tag.get("rpy", "0 0 0"), sep=" ")).as_matrix(),
                  np.fromstring(tag.get("xyz","0 0 0"), sep=" "))


FRAG = """#version 330
in vec3 point, normal;
uniform vec3 eye;
uniform int part;
uniform vec3 albedo;
uniform mat4 light;
in vec2 st;
uniform sampler2D depth, diffuse;
out vec4 color;
void main(){
    vec3 s = (light*vec4(point,1)).xyz*.5+.5;
    float shade = 0.;
    for(int i=-1;i<=1;i++) for(int j=-1;j<=1;j++) {
        float d=texture(depth,s.xy+vec2(i,j)*.0017).r;
        shade += step(d+.0018,s.z)/9.;
    }
    if (any(greaterThan(abs(s-vec3(.5)),vec3(.5)))) shade=0.;
    if(part==2){
        vec2 p = point.xy*20.;
        vec2 l = abs(fract(p+.5)-.5)/fwidth(p);
        float grid = 1.-smoothstep(.0,1.,min(l.x,l.y));
        float r=length(point.xy-vec2(.025,0));
        float base=.24*exp(-r*r*150.);
        float fade=1.-smoothstep(.25,1.,length(point.xy-vec2(.15,0)));
        vec3 c=vec3(.926,.938,.946)-(.065*grid+.022)*fade;
        color=vec4(c*(1.-base-.18*shade),1);
    }else{
        vec3 n=normalize(normal),v=normalize(eye-point);
        vec3 key=normalize(vec3(.45,-.55,1.1));
        float diff=max(0.,dot(n,key))*(1.-.75*shade);
        float rim=max(0.,dot(n,normalize(vec3(-.7,.8,.65))));
        float spec=pow(max(0.,dot(n,normalize(key+v))),40.);
        vec3 c=part==0?vec3(1.,.50,.065):vec3(.16,.19,.22);
        if(part==3)c=albedo;
        if(part==4)c=texture(diffuse, st).rgb;
        c*=.67+.36*diff+.14*n.z+.13*rim;
        c+=.19*spec*(1.-shade)+.1*pow(1.-max(0.,dot(n,v)),3.)+.065*rim;
        color=vec4(c,1);
    }
}"""


class Display:
    def __init__(self, model, names):
        ctx = self.ctx = gl.create_standalone_context(backend="egl")
        self.size = (1000, 760)
        self.out = ctx.simple_framebuffer(self.size)
        self.wrist_out = ctx.simple_framebuffer(wrist.SIZE)
        self.gripper = names.index(wrist.LINK)
        self.prog = ctx.program(vertex_shader=camera_vs, fragment_shader=FRAG)
        self.depth = ctx.program(vertex_shader=shadow_vs, fragment_shader="#version 330\nvoid main(){}")
        self.light = np.diag([1.35, 1.35, -.65, 1.]) @ look(np.array([.45, -.55, 1.1]), [0, 0, 0])
        self.light[2, 3] -= .75
        write(self.prog, "light", self.light)
        self.shadow = ctx.depth_texture((1024, 1024))
        self.shadow.compare_func = ''
        self.shadow.repeat_x = self.shadow.repeat_y = False
        self.fb = ctx.framebuffer(depth_attachment=self.shadow)
        self.parts = []
        cache = {}
        tree = ElementTree.parse(model)
        for link in tree.findall('link'):
            for visual in link.findall('visual'):
                path = model.parent / visual.find('geometry/mesh').get('filename')
                if path not in cache:
                    cache[path] = self.mesh(trimesh.load(path))
                part = int(visual.find('material').get('name') == 'sts3215')
                self.parts.append((names.index(link.get('name')), link_offset(visual), part, *cache[path]))
        for _, size, local in wrist.housing():
            self.parts.append((self.gripper, local, 1, *self.mesh(trimesh.creation.box(size))))
        self.props = [self.mesh(tabletop.mesh(spec)) for spec in tabletop.PROPS]
        self.prog['diffuse'].value = 1
        self.textures = {}
        for i, spec in enumerate(tabletop.PROPS):
            if spec.shape == 'glb':
                image = tabletop.texture(spec).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                tex = ctx.texture(image.size, 3, image.tobytes())
                tex.build_mipmaps()
                self.textures[i] = tex
        table = trimesh.creation.box([12., 12., .1])
        table.apply_translation([0., 0., -.05])
        self.floor = self.mesh(table)[0]
        self.last = None

    def mesh(self, mesh):
        # Keep sharp edges on the printed parts.
        verts = self.ctx.buffer(np.column_stack([mesh.triangles.reshape(-1, 3),
                                                mesh.face_normals.repeat(3, axis=0)]).astype('f4'))
        inputs = [(verts, '3f 3f', 'pos', 'norm')]
        if mesh.visual.kind == 'texture':
            uv = self.ctx.buffer(mesh.visual.uv[mesh.faces].astype('f4'))
            inputs.append((uv, '2f', 'uv'))
        return (self.ctx.vertex_array(self.prog, inputs),
                self.ctx.vertex_array(self.depth, [(verts, '3f 12x', 'pos')]))

    def draw(self, state, camera):
        key = (tuple(round(x, 2) for x in state['actual']), camera,
               tuple(round(v, 5) for pose in state['props'] for v in pose))
        if self.last == key:
            return self.image
        if camera == 'wrist':
            world = wrist.world_from_camera(state['poses'][self.gripper])
            eye = world[:3, 3]
            vp = wrist.projection() @ np.linalg.inv(world)
            output = self.wrist_out
        else:
            output = self.out
            yaw, pitch, zoom = camera
            a, b = np.deg2rad([yaw, pitch])
            aim = np.array([.135, 0., .153])
            eye = aim + .94/zoom*np.array([np.cos(a)*np.cos(b), np.sin(a)*np.cos(b), np.sin(b)])
            vp = np.array([[2.15*.76, 0, 0, 0], [0, 2.15, 0, 0],
                           [0, 0, -1.01, -.08], [0, 0, -1., 0]]) @ look(eye, aim)
        prog = self.prog
        prog['eye'].value = tuple(eye)
        write(prog, 'vp', vp)
        poses = np.asarray(state['poses'])
        rotations = Rotation.from_quat(poses[:, [4, 5, 6, 3]]).as_matrix()
        links = [matrix(r, p[:3]) for r, p in zip(rotations, poses)]
        self.ctx.enable(gl.DEPTH_TEST | gl.CULL_FACE)
        self.fb.use()
        self.fb.clear(depth=1.)
        models = []
        for i, offset, part, vao, shadow in self.parts:
            m = links[i] @ offset
            models.append((m, part, vao))
            write(self.depth, 'mvp', self.light @ m)
            shadow.render()
        for i, (pose, (vao, shadow)) in enumerate(zip(state['props'], self.props)):
            m = wrist.pose_matrix(pose)
            models.append((m, 3+i, vao))
            write(self.depth, 'mvp', self.light @ m)
            shadow.render()
        output.use()
        output.clear(.926, .938, .946)
        self.shadow.use(0)
        for m, part, vao in [*models, (np.eye(4), 2, self.floor)]:
            write(prog, 'model', m)
            if part-3 in self.textures:
                self.textures[part-3].use(1)
                part = 4
            elif part >= 3:
                prog['albedo'].value = tabletop.PROPS[part-3].color
                part = 3
            prog['part'].value = part
            vao.render()
        img = Image.frombytes("RGB", output.size, output.read(), "raw", "RGB", 0, -1)
        buf = BytesIO()
        img.save(buf, "JPEG", quality=91)
        self.last, self.image = key, buf.getvalue()
        return self.image
