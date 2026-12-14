// Respuesta de IVO en texto plano con **negritas** (montos, nombres, series), como en el PC.
import { ColorValue, Text } from 'react-native';

export function TextoIvo({ texto, color }: { texto: string; color: ColorValue }) {
  const partes = texto.split(/(\*\*[^*]+\*\*)/g);
  return (
    <Text style={{ color, fontSize: 15.5, lineHeight: 22.5 }} selectable>
      {partes.map((p, i) =>
        p.startsWith('**') && p.endsWith('**') && p.length > 4 ? (
          <Text key={i} style={{ fontWeight: '600' }}>
            {p.slice(2, -2)}
          </Text>
        ) : (
          p
        ),
      )}
    </Text>
  );
}
